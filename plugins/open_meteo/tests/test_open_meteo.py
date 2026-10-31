import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from dash_core.testing import make_app, make_registry, make_settings
from dt_plugins.open_meteo.normalize import normalize_current

FIXTURES = Path(__file__).parents[1] / "fixtures"
PLUGINS_DIR = Path(__file__).parents[2]


def _fixture() -> dict:
    return json.loads((FIXTURES / "current_madrid.json").read_text(encoding="utf-8"))


def test_normalize_current_real_fixture():
    out = normalize_current(_fixture())
    assert out["observed_at"] == "2026-10-19T20:00:00Z"
    assert out["kind"] == "model_current"
    assert out["location"] == {"lat": 40.417583, "lon": -3.739399, "elevation_m": 666.0}
    assert out["values"]["temperature_2m"] == {"value": 11.3, "unit": "°C"}
    assert out["values"]["wind_speed_10m"] == {"value": 0.58, "unit": "m/s"}
    assert out["values"]["weather_code"]["unit"] == "wmo"
    assert out["values"]["is_day"]["unit"] is None
    assert "time" not in out["values"] and "interval" not in out["values"]


@pytest.fixture
def client_with(tmp_path):
    def make(handler):
        settings = make_settings(tmp_path, plugins_dir=PLUGINS_DIR)
        registry = make_registry(settings, httpx.MockTransport(handler))
        registry.plugins["open-meteo"].plugin.RETRY_5XX_S = 0  # sin esperas reales en los reintentos
        return TestClient(make_app(settings, registry))
    return make


def test_current_route_returns_envelope(client_with):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = request.url
        return httpx.Response(200, json=_fixture())

    with client_with(handler) as client:
        r = client.get("/v1/x/open-meteo/current", params={"lat": 40.41681234, "lon": -3.7038})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["data"]["values"]["temperature_2m"]["value"] == 11.3
    assert body["meta"]["sources"] == ["open-meteo"]
    assert body["meta"]["license_notices"][0]["text"] == "Weather data by Open-Meteo.com"
    assert seen["url"].host == "api.open-meteo.com"
    assert seen["url"].params["latitude"] == "40.4168"
    assert seen["url"].params["timezone"] == "GMT"


def test_current_route_upstream_error_maps_to_503(client_with):
    with client_with(lambda req: httpx.Response(502)) as client:
        r = client.get("/v1/x/open-meteo/current", params={"lat": 40.4, "lon": -3.7})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "SOURCE_UNAVAILABLE"
    assert r.json()["error"]["trace_id"]


def test_current_route_validates_coordinates(client_with):
    with client_with(lambda req: httpx.Response(200, json=_fixture())) as client:
        r = client.get("/v1/x/open-meteo/current", params={"lat": 123, "lon": -3.7})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_PARAMETER"


@pytest.mark.live
async def test_live_current_shape():
    async with httpx.AsyncClient() as http:
        r = await http.get("https://api.open-meteo.com/v1/forecast",
                           params={"latitude": 40.4168, "longitude": -3.7038, "timezone": "GMT",
                                   "current": "temperature_2m,wind_speed_10m", "wind_speed_unit": "ms"})
    out = normalize_current(r.json())
    assert out["observed_at"].endswith("Z")
    assert "temperature_2m" in out["values"]


def _fx(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_forecast_records_real_fixture():
    from dt_plugins.open_meteo.normalize import forecast_records
    recs = forecast_records(_fx("fc_ifs.json"), site_key="c:39.47,-0.38", model="ecmwf_ifs025",
                            issued_at="2026-10-19T20:00:00Z")
    hourly = [r for r in recs if r.resolution == "hourly" and r.variable == "temperature_2m"]
    daily = [r for r in recs if r.resolution == "daily" and r.variable == "temperature_2m_max"]
    assert len(hourly) == 48 and len(daily) == 2
    assert hourly[0].valid_at.endswith("T00:00:00Z") and daily[0].valid_at.endswith("T00:00:00Z")


def test_archive_and_air_and_geocode_real_fixtures():
    from dt_plugins.open_meteo.normalize import archive_observations, forecast_records, geocode_results
    obs = archive_observations(_fx("archive.json"), site_key="c:39.47,-0.38")
    assert obs[0].observed_at == "1940-01-01T00:00:00Z" and obs[0].kind == "reanalysis"
    assert {o.variable for o in obs} == {"temperature_2m_max", "temperature_2m_min", "precipitation_sum"}
    air = forecast_records(_fx("aq.json"), site_key="c:40.42,-3.70", model="cams", issued_at="2026-10-19T20:00:00Z")
    assert {"european_aqi", "pm2_5", "grass_pollen"} <= {a.variable for a in air}
    geo = geocode_results(_fx("geocode.json"))
    assert geo[0]["name"] == "Valencia" and geo[0]["timezone"] == "Europe/Madrid"


def test_call_weight_matches_open_meteo_rules():
    from dt_plugins.open_meteo import call_weight
    assert call_weight({"current": "a,b,c"}) == 1.0
    assert call_weight({"forecast_days": 10, "hourly": ",".join("abcdefghij"), "daily": "x,y,z,w,v"}) == 1.5
    decade = call_weight({"start_date": "1940-01-01", "end_date": "1949-12-31", "daily": "a,b,c,d,e,f"})
    assert 260 < decade < 262


def test_flood_real_fixture():
    from dt_plugins.open_meteo.normalize import forecast_records
    river = forecast_records(_fx("flood_zaragoza.json"), site_key="c:41.65,-0.88", model="glofas",
                             issued_at="2026-10-20T19:00:00Z")
    assert {f.variable for f in river} == {"river_discharge", "river_discharge_max"} and river[0].resolution == "daily"


async def test_flood_skips_locations_without_river(tmp_path):
    from dash_core.testing import make_ctx
    from dt_plugins.open_meteo import create_plugin
    no_river = {"daily": {"time": ["2026-10-20", "2026-10-21"], "river_discharge": [None, None],
                          "river_discharge_max": [None, None]}}
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(200, json=no_river)
    ctx = make_ctx(FIXTURES.parent, tmp_path, transport=httpx.MockTransport(handler))
    plugin = create_plugin()
    plugin.register(ctx)
    await ctx.store.add_location(name="Madrid", lat=40.4168, lon=-3.7038)
    await plugin.ingest_flood()
    await plugin.ingest_flood()                               # la segunda vez ya no pregunta (7 días)
    assert calls == ["flood-api.open-meteo.com"]
    assert (await ctx.store.forecast_issues("c:40.42,-3.70")) == []
    await ctx.http.aclose()
    ctx.store.close()


def test_enrichment_keeps_the_given_timezone():
    from dt_plugins.open_meteo import enriched_timezone
    assert enriched_timezone("Europe/Madrid", {"timezone": "GMT"}) == "Europe/Madrid"
    assert enriched_timezone("UTC", {"timezone": "Atlantic/Canary"}) == "Atlantic/Canary"
    assert enriched_timezone(None, {}) == "UTC"


def _paced_plugin(tmp_path, handler):
    from dash_core.testing import make_ctx
    from dt_plugins.open_meteo import create_plugin
    ctx = make_ctx(FIXTURES.parent, tmp_path, transport=httpx.MockTransport(handler))
    from dash_core.sdk import WeightedRateLimiter
    plugin = create_plugin()
    plugin.register(ctx)
    plugin._per_minute = plugin._per_hour = WeightedRateLimiter(1e9, 60)     # sin esperas en el test
    return ctx, plugin


async def test_settings_pace_tasks_and_pick_models(tmp_path):
    """Ajustes de la edición Pages: cada tarea corre solo cuando toca y con los modelos elegidos."""
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=_fixture())
    ctx, plugin = _paced_plugin(tmp_path, handler)
    await ctx.store.kv_set("plugin-settings:open-meteo", {"current_every_min": 60, "models": "icon_eu, best_match, x"})
    await ctx.store.add_location(name="Madrid", lat=40.4168, lon=-3.7038)
    await plugin.ingest_current()
    await plugin.ingest_current()                                   # dentro de la hora: no vuelve a preguntar
    assert len([p for p in seen if "current" in p]) == 1
    assert await plugin._models() == ["best_match", "icon_eu"]      # orden canónico; «x» se ignora
    await ctx.http.aclose()
    ctx.store.close()


async def test_backfill_stops_at_daily_budget_and_resumes(tmp_path):
    calls = []

    def handler(request):
        calls.append(request.url.params["start_date"])
        return httpx.Response(200, json={"daily": {"time": []}})
    ctx, plugin = _paced_plugin(tmp_path, handler)
    await ctx.store.kv_set("plugin-settings:open-meteo", {"backfill_daily_budget": 600})
    plugin.BLOCK_PAUSE_S = 0
    loc = await ctx.store.add_location(name="Madrid", lat=40.4168, lon=-3.7038)
    assert await plugin.backfill_location(loc) is False             # ~261 por bloque de 10 años: caben 2
    assert calls == ["1940-01-01", "1950-01-01"]
    assert (await ctx.store.kv_get(f"open-meteo:backfill:{loc['site_key']}"))["daily_until"] == "1959-12-31"
    await ctx.store.kv_set("open-meteo:backfill-spent", {"day": "2000-01-01", "weight": 600})   # otro día
    assert await plugin.backfill_location(loc) is False
    assert calls[2] == "1960-01-01"                                 # sigue donde lo dejó
    await ctx.http.aclose()
    ctx.store.close()

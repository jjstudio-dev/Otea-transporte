from pathlib import Path

import httpx

from dash_core.sdk import Forecast, iso, parse_iso
from dash_core.testing import load_fixture, make_ctx
from dt_plugins.mar import call_weight, create_plugin
from dt_plugins.mar.normalize import (
    MARINE_VARIABLES,
    beach_rating,
    douglas,
    marine_records,
    surf_rating,
    tide_extremes,
)

PLUGIN_DIR = Path(__file__).parents[1]
CADIZ = "marine_cadiz_2026-10-21.json"
MADRID = "marine_madrid_interior_2026-10-21.json"
NOW = parse_iso("2026-10-21T09:20:00Z")                  # dentro de las fixtures, sea cual sea el día


def test_records_from_real_fixture_in_si():
    raw = load_fixture(PLUGIN_DIR, CADIZ)
    recs = marine_records(raw, site_key="c:36.53,-6.29", issued_at="2026-10-21T09:00:00Z")
    assert {r.variable for r in recs} == set(MARINE_VARIABLES)
    assert all(r.source == "mar" and r.model == "marine" and r.valid_at.endswith(":00Z") for r in recs)
    first_current = next(r for r in recs if r.variable == "ocean_current_velocity")
    kmh = raw["hourly"]["ocean_current_velocity"][0]
    assert raw["hourly_units"]["ocean_current_velocity"] == "km/h"
    assert abs(first_current.value - kmh / 3.6) < 1e-3                  # km/h -> m/s


def test_inland_fixture_gives_no_records():
    assert marine_records(load_fixture(PLUGIN_DIR, MADRID), site_key="c:40.42,-3.70", issued_at="x") == []


def test_tide_extremes_of_cadiz_are_semidiurnal():
    raw = load_fixture(PLUGIN_DIR, CADIZ)
    recs = marine_records(raw, site_key="s", issued_at="x")
    series = [[r.valid_at, r.value] for r in recs if r.variable == "sea_level_height_msl"]
    ext = tide_extremes(series)
    highs = [e for e in ext if e["type"] == "high"]
    lows = [e for e in ext if e["type"] == "low"]
    # 4 días de marea semidiurna: unas 7–8 pleamares y otras tantas bajamares, alternas
    assert 6 <= len(highs) <= 9 and 6 <= len(lows) <= 9
    assert all(a["type"] != b["type"] for a, b in zip(ext, ext[1:], strict=False))
    assert all(e["t"].endswith("Z") for e in ext)
    values = [v for _, v in series]
    assert max(e["h"] for e in highs) <= max(values) + 0.05 and min(e["h"] for e in lows) >= min(values) - 0.05


def test_tide_extreme_is_interpolated_between_hours():
    pts = [["2026-10-21T00:00:00Z", 0.0], ["2026-10-21T01:00:00Z", 1.0], ["2026-10-21T02:00:00Z", 0.5]]
    (ext,) = tide_extremes(pts)
    # El vecino posterior es más alto que el anterior: el máximo real cae algo después de la 01:00
    assert ext["type"] == "high" and ext["t"] == "2026-10-21T01:10:00Z"
    assert ext["h"] > 1.0


def test_douglas_scale():
    assert douglas(None) is None
    assert douglas(0.0)["name"] == "calma"
    assert douglas(0.4)["name"] == "marejadilla"
    assert douglas(1.25)["grade"] == 3
    assert douglas(1.3)["name"] == "fuerte marejada"
    assert douglas(20)["grade"] == 9


def test_beach_and_surf_ratings():
    assert beach_rating(wave_m=None, wind_ms=1, sea_c=24, air_c=28) is None
    assert beach_rating(wave_m=0.3, wind_ms=2, sea_c=23, air_c=29)["level"] == "bueno"
    regular = beach_rating(wave_m=0.3, wind_ms=7, sea_c=17, air_c=25)
    assert regular["level"] == "regular" and regular["reasons"] == ["viento moderado", "agua fría"]
    assert beach_rating(wave_m=1.6, wind_ms=None, sea_c=None, air_c=None)["level"] == "malo"
    assert surf_rating(swell_m=1.5, period_s=11, wind_ms=3)["level"] == "bueno"
    assert surf_rating(swell_m=1.5, period_s=11, wind_ms=9)["level"] == "regular"
    assert surf_rating(swell_m=0.3, period_s=12, wind_ms=0)["level"] == "flojo"
    assert surf_rating(swell_m=4.2, period_s=14, wind_ms=0)["level"] == "solo expertos"


def test_call_weight():
    assert call_weight({"hourly": ",".join(MARINE_VARIABLES), "past_days": 1, "forecast_days": 7}) == 1.6


async def test_ingest_and_summary_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    cadiz = await ctx.store.add_location(name="Cádiz", lat=36.5297, lon=-6.2925)
    await plugin.ingest()
    issues = await ctx.store.forecast_issues(cadiz["site_key"])
    assert issues and issues[0]["model"] == "marine"
    data = await plugin.summary(cadiz, NOW)
    assert data["status"] == "ok" and set(data["series"]) == {"wave_height", "swell_wave_height",
                                                              "sea_level_height_msl"}
    assert data["now"]["wave_height"] is not None and data["sea_state"]["name"]
    await ctx.http.aclose()
    ctx.store.close()


async def test_inland_location_is_skipped_and_reported(tmp_path):
    calls = []
    inland = load_fixture(PLUGIN_DIR, MADRID)

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(200, json=inland)
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(handler))
    plugin = create_plugin()
    plugin.register(ctx)
    madrid = await ctx.store.add_location(name="Madrid", lat=40.4168, lon=-3.7038)
    assert (await plugin.summary(madrid))["status"] == "pending"
    await plugin.ingest()
    await plugin.ingest()                                     # la segunda vez ya no pregunta (7 días)
    assert calls == ["marine-api.open-meteo.com"]
    assert (await plugin.summary(madrid))["status"] == "no_coast"
    await ctx.http.aclose()
    ctx.store.close()


async def test_summary_uses_open_meteo_wind_when_present(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Cádiz", lat=36.5297, lon=-6.2925)
    await plugin.ingest()
    hour = "2026-10-21T09:00:00Z"
    await ctx.store.upsert_forecast_issue([
        Forecast("open-meteo", "best_match", loc["site_key"], "wind_speed_10m", "hourly", hour, hour, 12.0)])
    data = await plugin.summary(loc, NOW)
    assert data["wind_speed_10m"] == 12.0
    assert data["beach"]["level"] == "malo" and "viento fuerte" in data["beach"]["reasons"]
    await ctx.http.aclose()
    ctx.store.close()


def test_sea_level_thresholds():
    from dt_plugins.mar import sea_level
    assert [sea_level(h) for h in (None, 1.0, 2.5, 4.2, 6.5)] == [None, None, "yellow", "orange", "red"]


async def test_nearby_reports_rough_sea_ahead(tmp_path):
    from datetime import timedelta
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Cádiz", lat=36.5297, lon=-6.2925)
    assert await plugin.nearby([loc], now=NOW) == []                       # sin previsión todavía
    issued = "2026-10-21T09:00:00Z"
    await ctx.store.upsert_forecast_issue([
        Forecast("mar", "marine", loc["site_key"], "wave_height", "hourly", issued,
                 iso(NOW + timedelta(hours=h)), v) for h, v in ((1, 1.2), (6, 3.1), (12, 2.0))])
    (item,) = await plugin.nearby([loc], now=NOW)
    assert item.level == "yellow" and "3.1 m" in item.title and item.family == "mar"
    assert ctx.capabilities["nearby"] == plugin.nearby
    await ctx.http.aclose()
    ctx.store.close()


async def test_wave_points_for_the_map_skip_inland(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await ctx.store.add_location(name="Cádiz", lat=36.5297, lon=-6.2925)
    await plugin.ingest()
    points = await plugin.wave_points(NOW)
    assert [p["name"] for p in points] == ["Cádiz"]
    p = points[0]
    assert p["wave_height"] > 0 and 0 <= p["wave_direction"] <= 360 and p["sea_state"]["grade"] >= 0
    await ctx.http.aclose()
    ctx.store.close()


async def test_grid_ingest_keeps_only_sea_points_with_current_in_ms(tmp_path):
    raw = load_fixture(PLUGIN_DIR, "marine_rejilla_2026-10-29.json")
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=raw)))
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest_grid()
    points = await plugin.grid_map_points()
    assert len(points) == len(raw) and all(p["grid"] and p["wave_height"] > 0 for p in points)
    first = raw[0]["current"]
    assert abs(points[0]["current_ms"] - first["ocean_current_velocity"] / 3.6) < 1e-2        # km/h -> m/s
    assert points[0]["current_direction"] == first["ocean_current_direction"]
    await ctx.http.aclose()
    ctx.store.close()

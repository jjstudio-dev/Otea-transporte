import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from dash_core.sdk import Observation, iso, parse_iso, station_key
from dash_core.testing import make_ctx
from dt_plugins.saih import create_plugin
from dt_plugins.saih.normalize import (
    extract_array,
    gauges,
    level_for,
    near,
    rain_gauges,
    rapid_rise,
    reservoirs,
    utm_to_latlon,
)

PLUGIN_DIR = Path(__file__).parents[1]
FIX = PLUGIN_DIR / "fixtures"
NOW = parse_iso("2026-10-21T08:27:00Z")                  # las capturas son de las 08:25 UTC
VALENCIA = {"id": "vlc", "name": "Valencia", "lat": 39.4699, "lon": -0.3763}
POYO = "jucar:13873"


def _page(kind: str) -> str:
    return (FIX / f"chj_mapa-{kind}_2026-10-21.html").read_text(encoding="utf-8")


def _arrays() -> dict[str, list[dict]]:
    return {"aforos": extract_array(_page("aforos"), "aforos"),
            "estaciones": extract_array(_page("lluvias"), "estaciones"),
            "embalses": extract_array(_page("embalses"), "embalses")}


def test_extract_arrays_from_real_pages():
    a = _arrays()
    assert (len(a["aforos"]), len(a["estaciones"]), len(a["embalses"])) == (80, 183, 25)
    assert extract_array("<html>sin datos</html>", "aforos") == []


def test_utm_to_latlon():
    assert utm_to_latlon(500000, 4000000) == pytest.approx((36.14472, -3.0), abs=1e-4)   # meridiano central
    lat, lon = utm_to_latlon(707809.85, 4372099.99)                                    # rambla del Poyo (N-III)
    assert 39.4 < lat < 39.55 and -0.65 < lon < -0.5


def test_gauges_with_official_thresholds():
    rows = gauges(_arrays()["aforos"], NOW)
    poyo = next(r for r in rows if r["id"] == POYO)
    assert poyo["thresholds_m3s"] == [30, 70, 150] and poyo["state"] == "ok" and poyo["level"] == "green"
    assert poyo["observed_at"].endswith("Z") and poyo["town"] == "Riba-roja"
    assert any(r["state"] == "stale" for r in rows)                          # hay estaciones sin dato actual
    late = gauges(_arrays()["aforos"], NOW + timedelta(hours=1))
    assert all(r["state"] != "ok" and r["level"] is None for r in late)      # una hora después, nada es actual


@pytest.mark.parametrize(("value", "level"), [(0, "green"), (30, "green"), (31, "yellow"), (70, "orange"),
                                              (150, "red"), (None, None)])
def test_level_for_thresholds(value, level):
    assert level_for(value, (30, 70, 150)) == level


def test_level_without_thresholds():
    assert level_for(500, (None, 70, 150)) is None


def test_rain_and_reservoirs():
    rain = rain_gauges(_arrays()["estaciones"], NOW)
    assert len(rain) == 183 and all("lluvia_1h" in r for r in rain)
    emb = reservoirs(_arrays()["embalses"], NOW)
    ulldecona = next(e for e in emb if e["name"] == "EMBALSE DE ULLDECONA")
    assert ulldecona["percent"] == pytest.approx(77.1, abs=0.1)
    assert ulldecona["margin_m"] == pytest.approx(3.87, abs=0.01) and ulldecona["level"] == "green"
    escalona = next(e for e in emb if e["name"] == "EMBALSE DE ESCALONA")
    assert escalona["percent"] > 100 and escalona["level"] == "green"     # laminación: el % no sirve para avisar


def test_rapid_rise():
    assert rapid_rise(20.0, 8.0, [30, 70, 150])
    assert not rapid_rise(0.3, 0.1, [30, 70, 150])                           # se triplica, pero es nada
    assert not rapid_rise(20.0, 15.0, [30, 70, 150])
    assert not rapid_rise(20.0, 8.0, None)


def test_near_valencia_includes_poyo():
    rows = near(gauges(_arrays()["aforos"], NOW), [VALENCIA], 50)
    assert rows and rows == sorted(rows, key=lambda r: r["distance_km"])
    assert POYO in {r["id"] for r in rows} and all(r["distance_km"] <= 50 for r in rows)


# ---------------------------------------------------------------------------------------------- plugin
def _transport(aforos=None, lluvias=None, embalses=None, fail_rain=False):
    a = _arrays()
    pages = {"/mapa-aforos": ("aforos", aforos or a["aforos"]),
             "/mapa-lluvias": ("estaciones", lluvias or a["estaciones"]),
             "/mapa-embalses": ("embalses", embalses or a["embalses"])}

    def handler(request):
        if fail_rain and request.url.path == "/mapa-lluvias":
            return httpx.Response(503)
        var, data = pages[request.url.path]
        return httpx.Response(200, text=f"<script>let {var} = {json.dumps(data)};</script>")
    return httpx.MockTransport(handler)


def _with(items, match, **changes):
    return [{**it, **changes} if match(it) else it for it in items]


async def _plugin(tmp_path, transport=None):
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=transport)
    plugin = create_plugin()
    plugin.register(ctx)
    await ctx.store.add_location(name="Valencia", lat=VALENCIA["lat"], lon=VALENCIA["lon"])
    return ctx, plugin


async def _alerts(ctx, at=NOW):
    """Avisos vigentes a la hora de la fixture (caducan a los 30 min: con la hora real ya no lo estarían)."""
    return await ctx.store.query_alerts(sources=["saih"], active_at=iso(at))


async def _close(ctx):
    await ctx.http.aclose()
    ctx.store.close()


async def test_poll_from_replay_stores_nearby_history_and_no_alerts(tmp_path):
    ctx, plugin = await _plugin(tmp_path)
    await plugin.poll(NOW)
    state = await plugin._state()
    assert len(state["gauges"]) == 80 and len(state["rain"]) == 183 and len(state["reservoirs"]) == 25
    rows = await ctx.store.series(station_key("saih", POYO), "river_discharge")
    assert len(rows) == 1
    assert await _alerts(ctx) == []            # un día seco: sin avisos
    await _close(ctx)


async def test_threshold_alert_and_it_clears(tmp_path):
    flood = _with(_arrays()["aforos"], lambda it: it["idVariable"] == "13873", lastValue=180)
    ctx, plugin = await _plugin(tmp_path, _transport(aforos=flood))
    await plugin.poll(NOW)
    (alert,) = await _alerts(ctx)
    assert alert["level"] == "red" and alert["hazard"] == "flood" and alert["properties"]["derived"]
    assert "180.0 m³/s" in alert["description"] and "Valencia" in alert["headline"]
    plugin.ctx.http = make_ctx(PLUGIN_DIR, tmp_path / "b", transport=_transport()).http
    await plugin.poll(NOW + timedelta(minutes=5))
    # Baja el caudal: el aviso no se renueva (caduca a los 30 min, y con la hora real supersede_alerts lo retira)
    rows = await ctx.store.query_alerts(sources=["saih"], include_inactive=True)
    assert [a for a in rows if a["sent"] == iso(NOW + timedelta(minutes=5))] == []
    await _close(ctx)


async def test_rapid_rise_alert(tmp_path):
    rising = _with(_arrays()["aforos"], lambda it: it["idVariable"] == "13873", lastValue=20)
    ctx, plugin = await _plugin(tmp_path, _transport(aforos=rising))
    before = NOW - timedelta(minutes=15)
    await ctx.store.upsert_observations([Observation("saih", "measured", station_key("saih", POYO), "river_discharge",
                                                     iso(before), 6.0)])
    await plugin.poll(NOW)
    (alert,) = await _alerts(ctx)
    assert alert["level"] == "yellow" and alert["event"] == "Subida rápida de caudal"
    await _close(ctx)


async def test_silent_gauge_after_high_flow(tmp_path):
    silent = _with(_arrays()["aforos"], lambda it: it["idVariable"] == "13873",
                   fldDFechaComunicacion="2026-10-21T07:50:00.000Z", lastValue=0)
    ctx, plugin = await _plugin(tmp_path, _transport(aforos=silent))
    await ctx.store.upsert_observations([Observation("saih", "measured", station_key("saih", POYO), "river_discharge",
                                                     "2026-10-21T07:50:00Z", 95.0)])
    await plugin.poll(NOW)
    (alert,) = await _alerts(ctx)
    assert alert["level"] == "orange" and "dejó de transmitir" in alert["description"]
    await _close(ctx)


async def test_heavy_rain_alert_and_partial_failure(tmp_path):
    a = _arrays()
    near_rain = near(rain_gauges(a["estaciones"], NOW), [VALENCIA], 50)[0]
    pid = near_rain["id"].split(":p")[1]
    wet = _with(a["estaciones"], lambda it: it["idEstacionRemota"] == pid, lluvia_1h=65, lluvia_12h=90)
    ctx, plugin = await _plugin(tmp_path, _transport(lluvias=wet))
    await plugin.poll(NOW)
    (alert,) = await _alerts(ctx)
    assert alert["level"] == "orange" and alert["hazard"] == "rain"
    ctx2, plugin2 = await _plugin(tmp_path / "b", _transport(fail_rain=True))
    await plugin2.poll(NOW)                                                 # sin la página de lluvia sigue
    state = await plugin2._state()
    assert state["rain"] == [] and len(state["gauges"]) == 80
    await _close(ctx)
    await _close(ctx2)


async def test_reservoir_near_spill_alert(tmp_path):
    full = [{**it, "valorCotaEmbalse": it["fldFCotaVertido"] - 0.3} if it["fldTNombre"] == "EMBALSE DE FORATA"
            else it for it in _arrays()["embalses"]]
    ctx, plugin = await _plugin(tmp_path, _transport(embalses=full))
    await plugin.poll(NOW)
    (alert,) = await _alerts(ctx)
    assert alert["level"] == "orange" and alert["event"] == "Embalse a punto de verter"
    await _close(ctx)


def test_routes(tmp_path):
    from fastapi.testclient import TestClient

    from dash_core.testing import make_app, make_registry, make_settings
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent)
    registry = make_registry(settings)
    with TestClient(make_app(settings, registry)) as client:
        # Directo al almacén: por la API, cada plugin reaccionaría a la ubicación nueva (relleno histórico…)
        loc = client.portal.call(lambda: registry.store.add_location(name="Valencia", lat=VALENCIA["lat"],
                                                                      lon=VALENCIA["lon"]))
        client.portal.call(registry.plugins["saih"].plugin.poll, NOW)
        near_ = client.get("/v1/x/saih/cercanas", params={"location_id": loc["id"]}).json()["data"]
        assert near_["radius_km"] == 50 and POYO in {g["id"] for g in near_["gauges"]}
        assert client.get("/v1/x/saih/cercanas", params={"location_id": "nope"}).status_code == 404
        assert len(client.get("/v1/x/saih/estaciones").json()["data"]["gauges"]) == 80
        serie = client.get(f"/v1/x/saih/serie/{POYO}").json()["data"]
        assert serie["variable"] == "river_discharge"

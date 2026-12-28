from pathlib import Path

from dash_core.testing import load_fixture, make_ctx
from dt_plugins.adsb_lol.normalize import normalize_aircraft
from dt_plugins.air_watch import create_plugin
from dt_plugins.air_watch.analyze import History, classify, emergencies, gnss_cells, loitering, military_surge

PLUGIN_DIR = Path(__file__).parents[1]
AT = "2026-10-19T21:00:00Z"


def real_items() -> list[dict]:
    return normalize_aircraft(load_fixture(PLUGIN_DIR, "adsb_lol_point_madrid.json"))


def test_real_snapshot_is_quiet():
    items = real_items()
    assert len(items) == 28 and emergencies(items) == [] and gnss_cells(items) == []
    approach = next(i for i in items if i["label"] == "IBE04ZV")                 # A320 a 884 m llegando a Madrid
    assert classify(approach, [], 650)["low"] is False                            # avión grande: no es vuelo bajo


def test_emergency_squawks():
    items = real_items()
    items[0] = {**items[0], "squawk": "7700"}
    items[1] = {**items[1], "squawk": "7500"}
    found = {e["code"]: e for e in emergencies(items)}
    assert found["7700"]["level"] == "orange" and found["7500"]["level"] == "red"


def test_gnss_cell_needs_several_degraded_aircraft():
    items = real_items()
    madrid = [i for i in items if 40 <= i["lat"] < 41 and -4 <= i["lon"] < -3]
    for i in madrid[:3]:
        i["gnss_degraded"], i["nac_p"] = True, 4
    [cell] = gnss_cells(items)
    assert cell["cell"] == "40:-4" and cell["degraded"] == 3 and cell["ratio"] >= 0.3


def test_military_surge_against_hourly_median():
    assert military_surge(3, [1, 1, 2]) is None                                   # poca base todavía
    assert military_surge(9, [1, 2, 2, 1, 3, 2, 2])["surge"] is True
    assert military_surge(4, [1, 2, 2, 1, 3, 2, 2])["surge"] is False


def _sprayer(n: int, gap_s: int, step_km: float = 0.0) -> list[dict]:
    """Avioneta a 120 m sobre el terreno haciendo pasadas de ida y vuelta (puntos construidos para el test)."""
    pts = []
    for k in range(n):
        heading = 0 if k % 2 == 0 else 180
        pts.append({"t": 1_792_540_000 + k * gap_s, "lat": 39.50 + (0.01 if k % 2 else 0),
                    "lon": -0.40 + k * step_km / 85, "alt_m": 140, "heading": heading, "speed": 50, "ground": False})
    return pts


def test_classify_low_flight_and_parallel_passes():
    item = {"id": "aaa", "category": "A1", "type": "AT8T", "alt_m": 140, "on_ground": False, "military": False}
    dense = classify(item, _sprayer(10, 60, 0.2), ground_m=20)
    assert dense["role"] == "pasadas paralelas" and dense["low"] and dense["agl_m"] == 120
    sparse = classify(item, _sprayer(4, 660), ground_m=20)                        # un punto cada 11 min
    assert sparse["role"] == "agrícola o extinción" and not sparse["dense"]
    heli = classify({**item, "type": None, "category": "A7"}, [], 20)
    assert heli["role"] == "helicóptero"


def test_loitering_needs_time_inside_a_small_area():
    pts = [{"t": 1000 + k * 600, "lat": 40.0 + (k % 2) * 0.05, "lon": -3.5, "ground": False} for k in range(7)]
    assert loitering(pts)["minutes"] == 60
    assert loitering(pts[:3]) is None
    far = [{**p, "lat": 40 + k} for k, p in enumerate(pts)]
    assert loitering(far) is None


def test_history_keeps_three_hours():
    h = History()
    h.update([{"id": "a", "lat": 40, "lon": -3}], "2026-10-19T10:00:00Z")
    h.update([{"id": "b", "lat": 40, "lon": -3}], "2026-10-19T14:00:00Z")
    assert set(h.points) == {"b"}


async def test_analyze_stores_events_and_alerts(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Madrid", lat=40.42, lon=-3.70)
    items = real_items()
    items[0] = {**items[0], "squawk": "7700"}
    work = {"id": "sprayer", "label": "EC-ABC", "callsign": None, "lat": 40.30, "lon": -3.60, "alt_m": 760.0,
            "on_ground": False, "heading_deg": 90, "speed_ms": 50.0, "type": "AT8T", "registration": "EC-ABC",
            "category": "A2", "squawk": "1200", "emergency": None, "military": False, "nac_p": 9,
            "gnss_degraded": False, "seen_pos_s": 1}
    await ctx.store.update_location(loc["id"], elevation_m=650.0)
    await plugin.analyze([*items, work], AT)
    by_type = {e["type"] for e in await ctx.store.query_events(sources=["air-watch"])}
    assert by_type == {"aircraft_emergency", "low_flight"}
    [alert] = await ctx.store.query_alerts(include_inactive=True)
    assert alert["level"] == "orange" and "7700" in alert["headline"] and alert["properties"]["derived"]
    low = (await ctx.store.query_events(types=["low_flight"]))[0]["properties"]
    assert low["role"] == "agrícola o extinción" and low["agl_m"] == 110 and low["location_id"] == loc["id"]
    items[0]["squawk"] = "1000"                                                    # termina la emergencia
    await plugin.analyze(items, "2026-10-19T21:11:00Z")
    assert await ctx.store.query_alerts() == []
    await ctx.http.aclose()
    ctx.store.close()


async def test_locations_are_read_right_after_boot(tmp_path, monkeypatch):
    """time.monotonic() puede contar desde el arranque del equipo: con menos de 5 min no debe parecer caché vigente."""
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await ctx.store.add_location(name="Madrid", lat=40.42, lon=-3.70)
    monkeypatch.setattr("dt_plugins.air_watch.time.monotonic", lambda: 10.0)
    assert [loc["name"] for loc in await plugin._locations()] == ["Madrid"]
    await ctx.http.aclose()
    ctx.store.close()


def test_flights_route_counts_per_day_with_rain(tmp_path):
    from functools import partial

    from fastapi.testclient import TestClient

    from dash_core.sdk import Observation
    from dash_core.testing import make_app, make_registry, make_settings

    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent, disabled_plugins=[])
    registry = make_registry(settings)
    plugin = registry.plugins["air-watch"].plugin
    with TestClient(make_app(settings, registry)) as client:
        store = client.app.state.store
        loc = client.portal.call(partial(store.add_location, name="Madrid", lat=40.42, lon=-3.70))
        now = client.portal.call(lambda: _now_iso())
        work = {"id": "sprayer", "label": "EC-ABC", "lat": 40.30, "lon": -3.60, "alt_m": 200.0, "on_ground": False,
                "heading_deg": 90, "speed_ms": 50.0, "type": "AT8T", "registration": "EC-ABC", "category": "A2",
                "military": False, "nac_p": 9, "gnss_degraded": False}
        client.portal.call(plugin.analyze, [work], now)
        day = now[:10]
        client.portal.call(store.upsert_observations, [
            Observation("open-meteo", "reanalysis", loc["site_key"], "precipitation", f"{day}T0{h}:00:00Z", 1.5)
            for h in range(2)] + [Observation("open-meteo", "model_current", loc["site_key"], "precipitation",
                                              f"{day}T05:00:00Z", 9.0)])
        d = client.get("/v1/x/air-watch/flights", params={"location_id": loc["id"]}).json()["data"]
        assert d["days"] == [{"date": day, "flights": {"agrícola o extinción": 1}, "total": 1}]
        assert d["rain"] == [{"date": day, "mm": 3.0}]                     # sin sumar la precipitación "ahora"
        assert client.get("/v1/x/air-watch/flights", params={"location_id": "nope"}).status_code == 404


async def _now_iso() -> str:
    from dash_core.sdk import iso, utcnow
    return iso(utcnow())

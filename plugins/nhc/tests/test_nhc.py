from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dash_core.testing import load_fixture, make_app, make_ctx, make_registry, make_settings
from dt_plugins.nhc import create_plugin
from dt_plugins.nhc.normalize import approach, in_polygon, parse_cone, parse_track, storm_event

PLUGIN_DIR = Path(__file__).parents[1]
FIX = PLUGIN_DIR / "fixtures"


def test_sample_maps_to_tropical_cyclones():
    storms = load_fixture(PLUGIN_DIR, "nhc_json_sample.json")["activeStorms"]
    gert = storm_event(next(s for s in storms if s["id"] == "al062023"))
    assert gert.type == "tropical_cyclone" and gert.title == "Gert (TD)"
    assert (gert.lat, gert.lon) == (17.1, -58.4) and round(gert.magnitude, 1) == 12.9 and gert.magnitude_unit == "m/s"
    assert gert.started_at == "2023-08-22T03:00:00Z" and gert.url.startswith("https://www.nhc.noaa.gov/")
    assert gert.properties["classification"] == "depresión tropical" and gert.properties["pressure_hpa"] == "1008"
    assert gert.properties["movement_speed_ms"] == round(9 * 0.44704, 2)


def test_track_kmz_local_times_to_utc():
    franklin = parse_track((FIX / "AL082023_006adv_TRACK.kmz").read_bytes())
    assert len(franklin) == 9 and franklin[0] == {"t": "2023-08-22T03:00:00Z", "lon": -70.2, "lat": 14.5,
                                                  "wind_ms": 23.1, "tau_h": 0}      # 11:00 PM EDT
    assert franklin[-1]["tau_h"] == 120 and franklin[-1]["t"] == "2023-08-27T00:00:00Z"
    harold = parse_track((FIX / "AL092023_003adv_TRACK.kmz").read_bytes())
    assert harold[1]["t"] == "2023-08-22T12:00:00Z"                                      # 7:00 AM CDT


def test_cone_polygon_and_point_inside():
    cone = parse_cone((FIX / "AL082023_006adv_CONE.kmz").read_bytes())
    ring = cone["coordinates"][0]
    assert cone["type"] == "Polygon" and ring[0] == ring[-1] and 4 < len(ring) <= 241
    assert in_polygon(16.3, -70.7, cone)                         # punto de la trayectoria a +24 h
    assert not in_polygon(40.0, -3.7, cone) and not in_polygon(0, 0, None)


def test_approach_closest_point_and_eta():
    track = parse_track((FIX / "AL082023_006adv_TRACK.kmz").read_bytes())
    cone = parse_cone((FIX / "AL082023_006adv_CONE.kmz").read_bytes())
    on_track = approach(track, cone, 16.3, -70.7)
    assert on_track["distance_km"] < 1 and on_track["at"] == "2023-08-23T00:00:00Z" and on_track["inside_cone"]
    far = approach(track, cone, 40.0, -3.7)
    assert far["distance_km"] > 4000 and not far["inside_cone"]
    assert approach([], cone, 0, 0) is None


def test_kml_size_limit(monkeypatch):
    from dt_plugins.nhc import normalize
    monkeypatch.setattr(normalize, "MAX_KML_BYTES", 100)
    with pytest.raises(ValueError, match="demasiado grande"):
        parse_cone((FIX / "AL082023_006adv_CONE.kmz").read_bytes())


async def test_poll_stores_cone_track_and_derived_alert(tmp_path, monkeypatch):
    from datetime import UTC, datetime
    monkeypatch.setattr("dt_plugins.nhc.utcnow", lambda: datetime(2023, 8, 22, 6, tzinfo=UTC))
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    inside = await ctx.store.add_location(name="Santo Domingo", lat=18.47, lon=-69.90)   # bajo el cono de Franklin
    await ctx.store.add_location(name="Punta Cana", lat=18.58, lon=-68.40)               # cerca, pero fuera
    await ctx.store.add_location(name="Madrid", lat=40.42, lon=-3.70)
    await plugin.poll()
    storms = {e["external_id"]: e for e in await ctx.store.query_events(sources=["nhc"])}
    assert set(storms) == {"al062023", "al082023", "al092023", "ep092023"}
    franklin = storms["al082023"]["properties"]
    assert len(franklin["track"]) == 9 and franklin["cone"]["type"] == "Polygon"
    assert storms["ep092023"]["properties"]["cone"] is None                  # sin KMZ en la muestra
    alerts = await ctx.store.query_alerts(active_at="2023-08-22T06:00:00Z")
    assert [a["external_id"] for a in alerts] == [f"al082023:{inside['id']}"]
    assert alerts[0]["properties"]["derived"] is True and "no es un aviso oficial" in alerts[0]["sender"]
    await plugin.poll()                                                        # mismo aviso: KMZ en memoria
    runs = await ctx.store.recent_runs(limit=2)
    assert [r["calls_made"] for r in runs] == [1, 7]                           # JSON solo / JSON + 6 KMZ
    await ctx.http.aclose()
    ctx.store.close()


def test_approach_route(tmp_path, monkeypatch):
    from datetime import UTC, datetime
    monkeypatch.setattr("dt_plugins.nhc.utcnow", lambda: datetime(2023, 8, 22, 6, tzinfo=UTC))
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent, disabled_plugins=[])
    registry = make_registry(settings)
    assert registry.plugins["nhc"].status == "loaded"
    tasks = {t.name: t for t in registry.tasks()}
    with TestClient(make_app(settings, registry)) as client:
        # directa al almacén: por la API, el alta lanzaría el relleno histórico de Open-Meteo
        loc = client.portal.call(partial(client.app.state.store.add_location, name="Santo Domingo", lat=18.47,
                                         lon=-69.90, watch_radius_km=500))
        client.portal.call(tasks["nhc.active"].fn)
        rows = client.get("/v1/x/nhc/approach", params={"location_id": loc["id"]}).json()["data"]
        assert rows[0]["storm"] == "al082023" and rows[0]["inside_cone"] and rows[0]["eta"]
        assert rows[0]["closest"]["distance_km"] < 500 and rows[0]["within_watch_radius"]
        assert client.get("/v1/x/nhc/approach", params={"location_id": "nope"}).status_code == 404
        events = client.get("/v1/events", params={"sources": "nhc", "from": "2020-01-01T00:00:00Z"}).json()
    assert events["features"]

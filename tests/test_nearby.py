"""Proximidad unificada: funciones puras de dash_core.nearby y la ruta /v1/nearby."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from dash_core.nearby import NearbyItem, event_level, from_alert, from_event, place, rank
from dash_core.store.models import Alert, Event
from dash_core.testing import make_app, make_registry, make_settings
from dash_core.timeutil import iso, parse_iso, utcnow

NOW = parse_iso("2026-10-21T12:00:00Z")
VLC = {"id": "vlc", "name": "Valencia", "lat": 39.47, "lon": -0.38, "watch_radius_km": 100}
MAD = {"id": "mad", "name": "Madrid", "lat": 40.42, "lon": -3.70, "watch_radius_km": 50}


@pytest.mark.parametrize(("ev", "level"), [
    ({"type": "earthquake", "magnitude": 2.5, "distance_km": 10}, None),
    ({"type": "earthquake", "magnitude": 3.8, "distance_km": 200}, None),          # no se siente a 200 km
    ({"type": "earthquake", "magnitude": 4.2, "distance_km": 30}, "yellow"),        # III: débil
    ({"type": "earthquake", "magnitude": 5.5, "distance_km": 15, "depth_km": 8}, "red"),
    ({"type": "earthquake", "magnitude": 5.0, "distance_km": 20}, "orange"),
    ({"type": "earthquake", "magnitude": 3.0, "distance_km": 300, "properties": {"alert": "yellow"}}, "yellow"),
    ({"type": "earthquake", "magnitude": 3.0, "distance_km": 300, "properties": {"tsunami": 1}}, "orange"),
    ({"type": "fire", "distance_km": 5}, "orange"),
    ({"type": "fire", "distance_km": 30}, "yellow"),
    ({"type": "fire", "distance_km": 120}, None),
    ({"type": "flood", "properties": {"alert": "red"}}, "red"),
    ({"type": "storm", "distance_km": 10}, None),
])
def test_event_level(ev, level):
    assert event_level(ev) == level


def test_place_picks_nearest_location_within_its_radius():
    near_vlc = NearbyItem(kind="x", title="a", level="yellow", lat=39.5, lon=-0.4)
    assert place(near_vlc, [VLC, MAD], lambda loc: loc["watch_radius_km"]).location_id == "vlc"
    far = NearbyItem(kind="x", title="b", level="yellow", lat=41.4, lon=2.17)            # Barcelona
    assert place(far, [VLC, MAD], lambda loc: loc["watch_radius_km"]) is None
    zone = NearbyItem(kind="alert", title="c", level="orange", location_id="mad")        # aviso de zona, sin punto
    assert place(zone, [VLC, MAD], lambda loc: 1).location_id == "mad"
    assert place(NearbyItem(kind="alert", title="d", level="red", location_id="zzz"), [VLC], lambda loc: 1) is None


def test_rank_orders_by_level_then_distance_and_dedupes():
    items = [
        NearbyItem(kind="x", title="lejos rojo", level="red", distance_km=90, id="1"),
        NearbyItem(kind="x", title="cerca amarillo", level="yellow", distance_km=1, id="2"),
        NearbyItem(kind="x", title="cerca naranja", level="orange", distance_km=5, id="3"),
        NearbyItem(kind="x", title="verde", level="green", distance_km=0, id="4"),
        NearbyItem(kind="x", title="lejos rojo (repetido, menos grave)", level="orange", distance_km=90, id="1"),
    ]
    out = rank(items, NOW)
    assert [i.title for i in out] == ["lejos rojo", "cerca naranja", "cerca amarillo"]
    assert [i.title for i in rank(items, NOW, min_level="orange", limit=1)] == ["lejos rojo"]


def test_from_alert_point_and_locations():
    base = {"source": "saih", "external_id": "x", "level": "red", "headline": "Poyo en rojo", "hazard": "flood",
            "sent": "2026-10-21T11:00:00Z", "expires": "2026-10-21T13:00:00Z"}
    (pt,) = from_alert({**base, "geometry": {"type": "Point", "coordinates": [-0.58, 39.47]}})
    assert (pt.lat, pt.lon, pt.family, pt.level) == (39.47, -0.58, "agua", "red")
    two = from_alert({**base, "areas": [{"geocodes": {"location_id": "a"}}, {"geocodes": {"location_id": "b"}}]})
    assert [i.location_id for i in two] == ["a", "b"]
    assert from_alert({**base, "level": None, "severity": None}) == []
    assert from_alert({**base}) == []                                        # sin punto ni ubicación: no se sabe dónde


def test_mmi_estimate():
    from dash_core.nearby import mmi_at
    assert 3 <= mmi_at(4.0, 20) < 4.5 and mmi_at(2.5, 10) < 3 and 3.5 <= mmi_at(6.0, 100) < 5
    assert mmi_at(9.5, 0) == 10.0 and mmi_at(1.0, 500) == 1.0


def test_from_event_skips_minor():
    ev = {"type": "earthquake", "magnitude": 4.0, "distance_km": 20, "lat": 39.5, "lon": -0.5, "source": "emsc-eq",
          "external_id": "q1", "title": "M4.0", "started_at": "2026-10-21T10:00:00Z"}
    item = from_event(ev)
    assert item.level == "yellow" and item.detail.startswith("Intensidad estimada aquí: I")
    assert from_event({**ev, "magnitude": 2.0}) is None


def test_route_joins_alerts_and_events(tmp_path):
    empty = tmp_path / "plugins"
    empty.mkdir()
    settings = make_settings(tmp_path, plugins_dir=empty)
    registry = make_registry(settings)
    now = utcnow()
    with TestClient(make_app(settings, registry)) as c:
        loc = c.post("/v1/locations", json={"name": "Valencia", "lat": 39.47, "lon": -0.38,
                                            "watch_radius_km": 100}).json()["data"]
        assert c.get("/v1/nearby").json()["data"]["items"] == []
        store = registry.store
        c.portal.call(store.upsert_alerts, [Alert(
            "saih", "poyo", "Caudal en umbral rojo", "extreme", iso(now - timedelta(minutes=5)),
            iso(now + timedelta(minutes=25)), level="red", hazard="flood", headline="Poyo en rojo",
            geometry={"type": "Point", "coordinates": [-0.58, 39.47]})])
        c.portal.call(store.upsert_events, [
            Event("emsc-eq", "q1", "earthquake", iso(now - timedelta(hours=2)), lat=39.6, lon=-0.6, magnitude=4.1,
                  title="M4.1 Valencia"),
            Event("emsc-eq", "q2", "earthquake", iso(now - timedelta(hours=2)), lat=39.6, lon=-0.6, magnitude=1.9,
                  title="M1.9"),
            Event("firms", "f1", "fire", iso(now - timedelta(hours=1)), lat=43.0, lon=-8.0, title="Fuego en Galicia")])
        d = c.get("/v1/nearby").json()["data"]
        assert [i["title"] for i in d["items"]] == ["Poyo en rojo", "M4.1 Valencia"]
        assert all(i["location_id"] == loc["id"] and i["distance_km"] < 100 for i in d["items"])
        assert c.get("/v1/nearby", params={"min_level": "red"}).json()["data"]["items"][0]["source"] == "saih"
        assert c.get("/v1/nearby", params={"location_id": "nope"}).status_code == 404


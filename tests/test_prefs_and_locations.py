"""Preferencias de la instancia y edición de ubicaciones (PATCH /v1/locations/{id})."""

import pytest
from fastapi.testclient import TestClient

from dash_core.testing import make_api_key, make_app, make_registry, make_settings


@pytest.fixture
def client(tmp_path):
    empty = tmp_path / "plugins"
    empty.mkdir()
    settings = make_settings(tmp_path, plugins_dir=empty)
    with TestClient(make_app(settings, make_registry(settings))) as c:
        yield c


def test_prefs_defaults_and_roundtrip(client):
    d = client.get("/v1/prefs").json()["data"]
    assert d["version"] == 1 and d["pages"] == {} and d["panel"]["nearby_enabled"] is True
    assert d["display"] == {"temperature": "c", "wind": "kmh", "time": "local", "density": "comfortable"}
    body = {**d, "pages": {"panel": {"order": ["saih.rios", "mar.mar"], "hidden": ["swpc.kp"],
                                     "size": {"mar.mar": "l"}}},
            "display": {**d["display"], "wind": "kn"}}
    r = client.put("/v1/prefs", json=body)
    assert r.status_code == 200
    again = client.get("/v1/prefs").json()["data"]
    assert again["pages"]["panel"]["hidden"] == ["swpc.kp"] and again["display"]["wind"] == "kn"


@pytest.mark.parametrize("bad", [
    {"unknown": 1},
    {"pages": {"panel": {"size": {"mar.mar": "xl"}}}},
    {"display": {"wind": "mph"}},
    {"panel": {"nearby_max": 0}},
])
def test_prefs_rejects_invalid(client, bad):
    r = client.put("/v1/prefs", json=bad)
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_PARAMETER"


def test_patch_location(client):
    loc = client.post("/v1/locations", json={"name": "Valencia", "lat": 39.47, "lon": -0.38}).json()["data"]
    r = client.patch(f"/v1/locations/{loc['id']}", json={"name": "Casa", "watch_radius_km": 80, "sort_order": 2})
    assert r.status_code == 200
    d = r.json()["data"]
    assert (d["name"], d["watch_radius_km"], d["sort_order"]) == ("Casa", 80, 2)
    assert client.patch(f"/v1/locations/{loc['id']}", json={"watch_radius_km": 5}).status_code == 400
    assert client.patch("/v1/locations/nope", json={"name": "x"}).status_code == 404


def test_writes_need_admin(tmp_path):
    empty = tmp_path / "plugins"
    empty.mkdir()
    settings = make_settings(tmp_path, plugins_dir=empty, auth="on")
    registry = make_registry(settings)
    with TestClient(make_app(settings, registry)) as c:
        reader = c.portal.call(make_api_key, registry.store, ["read:weather"])
        h = {"Authorization": f"Bearer {reader}"}
        assert c.get("/v1/prefs", headers=h).status_code == 200
        assert c.put("/v1/prefs", headers=h, json={}).status_code == 403

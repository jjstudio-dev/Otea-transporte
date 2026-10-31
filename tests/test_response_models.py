"""Esquemas de respuesta: cada ruta JSON del core declara su modelo y las respuestas reales lo cumplen."""

from datetime import UTC, datetime

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

FIXTURE_NOW = datetime(2026, 10, 19, 12, tzinfo=UTC)
TASKS = ["usgs-eq.day_m25", "gdacs.tc", "swpc.kp_3h", "adsb-lol.poll", "open-meteo.current", "meteoalarm.warnings",
         "firms.noaa20_europe", "nhc.active"]
# Rutas sin cuerpo JSON (web de los plugins y teselas) o fuera del contrato
NO_JSON = {"/v1/plugins/{plugin_id}/web/{path:path}", "/v1/tiles/{layer_id}/{z}/{x}/{y}"}


def _core_routes(app) -> list:
    """Rutas efectivas (con el prefijo /v1): FastAPI >= 0.150 envuelve cada include_router."""
    routes = [r for r in iter_route_contexts(app.routes) if isinstance(r.original_route, APIRoute)
              and r.path.startswith("/v1/") and not r.path.startswith("/v1/x/") and r.path not in NO_JSON]
    assert len(routes) > 30
    return routes


def _model(app, method: str, path: str):
    for r in _core_routes(app):
        if method in r.methods and r.path_regex.match(path):
            code = r.status_code or 200
            return r.responses[code]["model"]
    raise AssertionError(f"sin ruta para {method} {path}")


def test_every_core_route_declares_its_body(full_app):
    missing = [f"{sorted(r.methods)} {r.path}" for r in _core_routes(full_app)
               if "model" not in r.responses.get(r.status_code or 200, {})]
    assert not missing, f"rutas sin esquema de respuesta (responses=ok(...)): {missing}"


def test_real_responses_match_their_models(full_app, monkeypatch):
    monkeypatch.setattr("dash_api.routes.data.utcnow", lambda: FIXTURE_NOW)
    app = full_app
    om = app.state.registry.plugins["open-meteo"].plugin
    om.BLOCK_PAUSE_S = 0
    om._per_minute.limit = om._per_hour.limit = 1e9
    with TestClient(app) as client:
        created = client.post("/v1/locations", json={"name": "Valencia", "lat": 39.47, "lon": -0.376,
                                                     "timezone": "Europe/Madrid"})
        client.portal.call(app.state.bus.drain)
        tasks = {t.name: t for t in app.state.registry.tasks()}
        for name in TASKS:
            client.portal.call(tasks[name].fn)
        lid = created.json()["data"]["id"]
        key = client.post("/v1/admin/apikeys", json={"name": "t", "scopes": ["read:*"]})
        checked = [("POST", "/v1/locations", created), ("POST", "/v1/admin/apikeys", key)]
        for path in [
            "/v1/health", "/v1/ready", "/v1/plugins", "/v1/sources", "/v1/retention", "/v1/locations",
            f"/v1/locations/{lid}", "/v1/geocode?q=Valencia", f"/v1/weather/current?location_id={lid}",
            f"/v1/weather/forecast?location_id={lid}&hours=384", "/v1/events", "/v1/events/timeline",
            f"/v1/events/near?location_id={lid}&radius_km=5000&days=36500", "/v1/events/stats", "/v1/series",
            "/v1/series/swpc.kp", "/v1/tracks", f"/v1/history/variables?location_id={lid}",
            f"/v1/history/series?location_id={lid}&variable=temperature_2m_max",
            f"/v1/history/compare?location_id={lid}&variable=temperature_2m_max&years=1940&normal=1940-1940",
            f"/v1/history/forecast-evolution?location_id={lid}&variable=temperature_2m&valid_at=2026-10-19T12:00Z",
            f"/v1/history/records?location_id={lid}", "/v1/alerts", "/v1/alerts?include_inactive=true", "/v1/layers",
            "/v1/layers/rainviewer.radar/frames", "/v1/auth/status", "/v1/admin/apikeys", "/v1/ingest/schemas",
        ]:
            checked.append(("GET", path.split("?")[0], client.get(path)))
        checked.append(("DELETE", f"/v1/locations/{lid}", client.delete(f"/v1/locations/{lid}")))
        for method, path, resp in checked:
            assert resp.status_code < 300, (path, resp.text[:300])
            TypeAdapter(_model(app, method, path)).validate_python(resp.json())
        # las listas que importan no pueden venir vacías: si no, el test no comprueba nada
        assert client.get("/v1/alerts?include_inactive=true").json()["data"]["alerts"]
        assert client.get("/v1/events").json()["features"]


@pytest.mark.parametrize("path", ["/v1/locations/nope", "/v1/layers/nope/frames"])
def test_errors_match_error_body(full_app, path):
    from dash_core.responses import ErrorBody
    with TestClient(full_app) as client:
        resp = client.get(path)
    assert resp.status_code == 404
    ErrorBody.model_validate(resp.json())

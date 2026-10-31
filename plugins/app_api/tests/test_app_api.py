"""Addon app_api: flujo completo, scopes, solo lectura, cursor, exportación y stream."""

import csv
import io
import json
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dash_core.sdk import Event, Forecast, Observation, SeriesPoint, iso, utcnow
from dash_core.testing import make_api_key, make_app, make_registry, make_settings

PLUGINS = Path(__file__).resolve().parents[2]


async def _seed(store) -> dict:
    loc = await store.add_location(name="Valencia", lat=39.47, lon=-0.38, timezone="Europe/Madrid")
    site, now = loc["site_key"], utcnow().replace(minute=0, second=0, microsecond=0)
    await store.upsert_observations(
        [Observation("open-meteo", "reanalysis", site, var, f"2020-01-{d:02d}T00:00:00Z", float(d + i))
         for i, var in enumerate(("temperature_2m_max", "precipitation_sum")) for d in range(1, 31)]
        + [Observation("open-meteo", "model_current", site, "temperature_2m", iso(now), 18.5)])
    await store.upsert_forecast_issue(
        [Forecast("open-meteo", "ecmwf_ifs025", site, "temperature_2m", "hourly", iso(now),
                  iso(now + timedelta(hours=h)), 15.0 + h) for h in range(60)]
        + [Forecast("open-meteo", "ecmwf_ifs025", site, "temperature_2m_max", "daily", iso(now),
                    iso((now + timedelta(days=d)).replace(hour=0)), 20.0 + d) for d in range(8)])
    await store.upsert_events([Event("usgs-eq", f"q{i}", "earthquake", iso(now - timedelta(hours=i)), lat=39.5,
                                     lon=-0.4, magnitude=2.0 + i / 10) for i in range(5)])
    await store.upsert_series([SeriesPoint("swpc", "swpc.kp", iso(now - timedelta(hours=3 * i)), 2.0 + i)
                               for i in range(4)])
    run = await store.start_run("open-meteo", "current")
    from dash_core.sdk import IngestResult
    await store.finish_run(run, IngestResult(read=1, accepted=1))
    return loc


@pytest.fixture
def app_client(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGINS, auth="on", rate_limit_per_min=0)
    app = make_app(settings, make_registry(settings))
    with TestClient(app) as client:
        store = app.state.store
        loc = client.portal.call(_seed, store)
        keys = {name: client.portal.call(make_api_key, store, scopes, name)
                for name, scopes in {"movil": ["read:weather", "read:history"], "sync": ["read:*"],
                                     "export": ["export"], "stream": ["stream"],
                                     "shared": ["read:*", "client:shared"]}.items()}
        yield client, app, loc, {k: {"Authorization": f"Bearer {v}"} for k, v in keys.items()}, keys


def test_plugin_is_a_read_only_service(app_client):
    _, app, _, _, _ = app_client
    p = app.state.registry.plugins["app-api"]
    assert p.status == "loaded" and p.manifest.category == "service"
    with pytest.raises(PermissionError):
        p.ctx.store.upsert_events([])
    with pytest.raises(PermissionError):
        p.ctx.store.list_api_keys()
    with pytest.raises(PermissionError):
        p.ctx.store.kv_set("x", 1)


def test_scopes_per_endpoint(app_client):
    client, _, loc, h, _ = app_client
    base = "/v1/x/app-api"
    assert client.get(f"{base}/catalog").status_code == 401
    assert client.get(f"{base}/catalog", headers=h["movil"]).status_code == 200
    assert client.get(f"{base}/sync", headers=h["movil"]).status_code == 403           # exige read:*
    assert client.get(f"{base}/export", params={"dataset": "events"}, headers=h["movil"]).status_code == 403
    assert client.get(f"{base}/export", params={"dataset": "events"}, headers=h["export"]).status_code == 200
    assert client.get(f"{base}/summary", params={"location_id": loc["id"]}, headers=h["export"]).status_code == 403


def test_catalog_and_summary(app_client):
    client, _, loc, h, _ = app_client
    cat = client.get("/v1/x/app-api/catalog", headers=h["movil"]).json()
    assert cat["meta"]["app_api_version"] == "1.0"
    location = cat["data"]["locations"][0]
    assert {v["variable"] for v in location["variables"]} >= {"temperature_2m_max", "precipitation_sum"}
    assert {s["series_key"] for s in cat["data"]["series"]} == {"swpc.kp"}
    assert "app-api" in {p["id"] for p in cat["data"]["plugins"]}

    summary = client.get("/v1/x/app-api/summary", params={"location_id": loc["id"]}, headers=h["movil"]).json()
    data = summary["data"]
    assert data["now"]["temperature_2m"] == 18.5
    assert data["hourly"]["model"] == "ecmwf_ifs025"
    assert 45 <= len(data["hourly"]["series"]["temperature_2m"]) <= 50       # solo las próximas 48 h
    assert data["daily"]["ecmwf_ifs025"]["series"]["temperature_2m_max"]
    assert len(data["events"]) == 5 and data["kp"]["v"] == 2.0                # eventos de los últimos 3 días
    assert summary["meta"]["freshness"]["open-meteo"]["status"] == "fresh"
    assert any(n["source"] == "open-meteo" for n in summary["meta"]["license_notices"])
    assert client.get("/v1/x/app-api/summary", params={"location_id": "x"}, headers=h["movil"]).status_code == 404


def test_history_blocks_with_cursor(app_client):
    client, _, loc, h, _ = app_client
    params = {"location_id": loc["id"], "variables": "temperature_2m_max,precipitation_sum", "limit": 12}
    got = {"temperature_2m_max": [], "precipitation_sum": []}
    cursor, pages = None, 0
    while True:
        body = client.get("/v1/x/app-api/history", params={**params, **({"cursor": cursor} if cursor else {})},
                          headers=h["movil"]).json()["data"]
        for var, points in body["series"].items():
            got[var] += points
        pages += 1
        if not body["has_more"]:
            break
        cursor = body["cursor"]
    assert pages == 3
    assert [p[0][8:10] for p in got["temperature_2m_max"]] == [f"{d:02d}" for d in range(1, 31)]  # sin huecos
    assert got["precipitation_sum"][0] == ["2020-01-01T00:00:00Z", 2.0]
    bad = client.get("/v1/x/app-api/history", params={**params, "cursor": "basura"}, headers=h["movil"])
    assert bad.status_code == 400


def test_sync_cursor_never_loses_or_duplicates(app_client):
    client, app, loc, h, _ = app_client
    store = app.state.store
    seen, cursor = [], None
    for _ in range(10):
        body = client.get("/v1/x/app-api/sync", params={"datasets": "events,series", "limit": 2,
                                                        **({"cursor": cursor} if cursor else {})},
                          headers=h["sync"]).json()["data"]
        seen += [("e", e["external_id"]) for e in body["events"]] + [("s", s["at"]) for s in body["series"]]
        cursor = body["cursor"]
        if not body["has_more"]:
            break
    assert len(seen) == len(set(seen)) == 9                                    # 5 eventos + 4 puntos de Kp

    client.portal.call(store.upsert_events, [Event("usgs-eq", "q9", "earthquake", "2026-10-20T00:00:00Z", lat=1, lon=1),
                                             Event("usgs-eq", "q1", "earthquake", "2026-10-20T01:00:00Z", lat=1, lon=1,
                                                   magnitude=6.0)])
    body = client.get("/v1/x/app-api/sync", params={"datasets": "events,series", "cursor": cursor},
                      headers=h["sync"]).json()["data"]
    assert sorted(e["external_id"] for e in body["events"]) == ["q1", "q9"] and body["series"] == []
    again = client.get("/v1/x/app-api/sync", params={"datasets": "events", "cursor": body["cursor"]},
                       headers=h["sync"]).json()["data"]
    assert again["events"] == [] and not again["has_more"]

    obs = client.get("/v1/x/app-api/sync", params={"datasets": "observations", "location_id": loc["id"],
                                                   "limit": 5000}, headers=h["sync"]).json()["data"]
    assert len(obs["observations"]) == 61
    assert client.get("/v1/x/app-api/sync", params={"datasets": "observations"}, headers=h["sync"]).status_code == 400


def test_export_matches_store(app_client):
    client, _, loc, h, _ = app_client
    r = client.get("/v1/x/app-api/export", params={"dataset": "observations", "location_id": loc["id"],
                                                   "variables": "temperature_2m_max"}, headers=h["export"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    hist = client.get("/v1/history/series", params={"location_id": loc["id"], "variable": "temperature_2m_max"},
                      headers=h["sync"]).json()["data"]["points"]
    assert [[x["t"], float(x["v"])] for x in rows] == hist

    nd = client.get("/v1/x/app-api/export", params={"dataset": "series", "series_key": "swpc.kp", "format": "json"},
                    headers=h["export"])
    assert len([json.loads(line) for line in nd.text.splitlines()]) == 4
    geo = client.get("/v1/x/app-api/export", params={"dataset": "events", "format": "geojson"},
                     headers=h["export"]).json()
    assert geo["type"] == "FeatureCollection" and len(geo["features"]) == 5
    assert client.get("/v1/x/app-api/export", params={"dataset": "series", "format": "geojson"},
                      headers=h["export"]).status_code == 400


def test_license_filter_only_for_shared_clients(app_client):
    client, app, _, h, _ = app_client
    usgs = app.state.registry.plugins["usgs-eq"].manifest
    usgs.license_policies.append("no-redistribution")
    try:
        mine = client.get("/v1/x/app-api/sync", params={"datasets": "events"}, headers=h["sync"]).json()["data"]
        shared = client.get("/v1/x/app-api/sync", params={"datasets": "events"}, headers=h["shared"]).json()["data"]
        assert len(mine["events"]) == 5 and shared["events"] == []
    finally:
        usgs.license_policies.remove("no-redistribution")


def test_stream_pushes_bus_events(app_client):
    client, app, _, h, keys = app_client
    with client.websocket_connect("/v1/x/app-api/stream?topics=events,ingest", headers=h["stream"]) as ws:
        assert ws.receive_json()["type"] == "hello"
        client.portal.call(app.state.bus.publish, "events.earthquake.created",
                           {"source": "usgs-eq", "type": "earthquake", "items": [{"external_id": "x"}]})
        msg = ws.receive_json()
        assert (msg["type"], msg["topic"], msg["data"]["items"]) == ("event", "events", [{"external_id": "x"}])
    # token por subprotocolo (navegadores) y rechazo sin scope
    with client.websocket_connect("/v1/x/app-api/stream", subprotocols=["dt.v1", f"dt.token.{keys['stream']}"]) as ws:
        assert ws.receive_json()["type"] == "hello"
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/v1/x/app-api/stream", headers=h["movil"]) as ws:
            ws.receive_json()
    assert exc.value.code == 1008

"""Kit de pruebas y modo replay sin red."""

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import PLUGINS
from dash_core.plugins import PluginRegistry
from dash_core.testing import ReplayTransport, load_fixture, make_app, make_ctx

PLUGIN_YAML = "id: demo\nname: Demo\nversion: 0.1.0\ncategory: demo\npermissions: { allowed_hosts: [api.demo.org] }\n"


def _plugin(tmp_path, replay: str):
    d = tmp_path / "plugins" / "demo"
    (d / "fixtures").mkdir(parents=True)
    (d / "plugin.yaml").write_text(PLUGIN_YAML, encoding="utf-8")
    (d / "fixtures" / "a.json").write_text('{"ok": 1}', encoding="utf-8")
    (d / "fixtures" / "b.txt").write_text("hola", encoding="utf-8")
    (d / "fixtures" / "replay.yaml").write_text(replay, encoding="utf-8")
    return d


async def test_replay_rules_first_match_query_and_unmatched(tmp_path):
    _plugin(tmp_path, """
routes:
  - { host: api.demo.org, path: /v1/x, query: { k: null, f: json }, fixture: a.json }
  - { host: api.demo.org, path: /v1/x, fixture: b.txt }
  - { host: api.demo.org, path: /v1/none, status: 404, json: { message: nada } }
  - { host: api.demo.org, path: /tile, builtin: png_1px }
  - { host: api.demo.org, path: /d/, suffix: .index, fixture: a.json }
  - { host: api.demo.org, path: /d/, fixture: b.txt }
""")
    t = ReplayTransport(tmp_path / "plugins")
    async with httpx.AsyncClient(transport=t) as c:
        assert (await c.get("https://api.demo.org/v1/x?k=1&f=json")).json() == {"ok": 1}
        txt = await c.get("https://api.demo.org/v1/x?f=json")             # falta k -> segunda regla
        assert txt.text == "hola" and txt.headers["content-type"].startswith("text/plain")
        assert (await c.get("https://api.demo.org/v1/none")).status_code == 404
        png = await c.get("https://api.demo.org/tile/1/2/3")
        assert png.headers["content-type"] == "image/png" and png.content.startswith(b"\x89PNG")
        assert (await c.get("https://api.demo.org/d/2026/x.index")).json() == {"ok": 1}   # suffix
        assert (await c.get("https://api.demo.org/d/2026/x.grib2")).text == "hola"
        assert (await c.get("https://otro.org/")).status_code == 599
    assert t.unmatched == ["otro.org/"] and len(t.calls) == 7


@pytest.mark.parametrize("bad", ["routes: [{ host: a.org, fixture: a.json, json: {} }]",
                                 "routes: [{ host: a.org, fixtur: a.json }]",
                                 "routes: [{ host: a.org, builtin: gif }]"])
def test_replay_rejects_invalid_rules(tmp_path, bad):
    _plugin(tmp_path, bad)
    with pytest.raises(ValueError):
        ReplayTransport(tmp_path / "plugins")


def test_every_replay_fixture_exists():
    t = ReplayTransport(PLUGINS)
    assert t.routes
    missing = [str(r.fixture_path) for r in t.routes if r.fixture and not r.fixture_path.exists()]
    assert not missing


def test_replay_mode_from_settings_runs_all_tasks_offline(make_settings):
    """DT_HTTP_REPLAY=fixtures: todas las tareas de todas las fuentes terminan sin red real."""
    settings = make_settings(http_replay="fixtures")
    registry = PluginRegistry(settings).discover()
    replay = registry._http_transport
    assert isinstance(replay, ReplayTransport)
    om = registry.plugins["open-meteo"].plugin
    om._per_minute.limit = om._per_hour.limit = 1e9
    app = make_app(settings, registry)
    with TestClient(app) as client:
        for task in registry.tasks():
            client.portal.call(task.fn)
        runs = client.get("/v1/sources").json()["data"]["summary"]
    assert runs and not [r for r in runs if r["last_status"] == "failed"]
    assert not replay.unmatched


def test_invalid_replay_mode_is_rejected(make_settings):
    with pytest.raises(ValueError, match="DT_HTTP_REPLAY"):
        PluginRegistry(make_settings(http_replay="internet"))


async def test_make_ctx_and_load_fixture(tmp_path):
    ctx = make_ctx(PLUGINS / "usgs_eq", tmp_path)
    assert ctx.plugin_id == "usgs-eq"
    r = await ctx.http.get("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson")
    assert r.json() == load_fixture(PLUGINS / "usgs_eq", "2.5_day.json")
    async with ctx.ingest("usgs-eq", "test") as run:
        run.calls += 1
    assert (await ctx.store.source_summary())[0]["last_status"] == "success"
    await ctx.http.aclose()
    ctx.store.close()


def test_shift_moves_dated_fixtures_to_today_only_when_asked():
    from datetime import date

    from dash_core.testing import shift_to_today

    body = {"hourly": {"time": ["2026-10-19T00:00", "2026-10-20T23:00"]}, "daily": {"time": ["2026-10-19"]},
            "timezone": "GMT", "elevation": 650}
    moved = shift_to_today(body, date(2027, 3, 1))
    assert moved["hourly"]["time"] == ["2027-03-01T00:00", "2027-03-02T23:00"]
    assert moved["daily"]["time"] == ["2027-03-01"] and moved["timezone"] == "GMT" and moved["elevation"] == 650

    plain = ReplayTransport(PLUGINS)
    shifted = ReplayTransport(PLUGINS, shift=True)
    req = httpx.Request("GET", "https://api.open-meteo.com/v1/forecast?models=ecmwf_ifs025&hourly=x")
    assert plain.handle_request(req).json()["hourly"]["time"][0].startswith("2026-10-19")
    today = date.today().isoformat()
    assert shifted.handle_request(req).json()["hourly"]["time"][0].startswith(today)
    archive = httpx.Request("GET", "https://archive-api.open-meteo.com/v1/archive?daily=x")
    assert shifted.handle_request(archive).json()["daily"]["time"][0] == "1940-01-01"   # sin shift: no se mueve

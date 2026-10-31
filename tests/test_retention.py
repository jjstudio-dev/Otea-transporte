"""Retención por tabla, caché de teselas y vigilante de disco (E7)."""

import os
import time
from collections import namedtuple
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from dash_core import retention, tilecache
from dash_core.bus import InProcessBus
from dash_core.coretasks import DiskWatch, core_tasks
from dash_core.disk import disk_state
from dash_core.store import Observation, SQLiteStore, TrackPoint
from dash_core.testing import make_app

NOW = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
Usage = namedtuple("Usage", "total used free")


def test_defaults_keep_everything_but_logs_trails_and_old_snapshots(make_settings):
    cfg = retention.load(make_settings())
    assert cfg.source == "valores por defecto"
    cut = retention.cutoffs(cfg, now=NOW)
    assert set(cut) == {"track_points", "ingest_runs", "snapshots"}           # observaciones, eventos…: siempre
    assert cut["track_points"] == "2026-09-20T12:00:00Z"
    full = retention.cutoffs(cfg, emergency=True, now=NOW)
    assert full["forecasts"] == "2025-10-20T12:00:00Z" and "observations" not in full


def test_yaml_overrides_and_validation(make_settings, tmp_path):
    f = tmp_path / "retention.yaml"
    f.write_text("tables:\n  observations: { keep_days: 3650 }\n  track_points: { keep_days: null }\n"
                 "tiles: { max_gb: 1 }\ndisk: { warn_used: 0.6, act_used: 0.8 }\n", encoding="utf-8")
    cfg = retention.load(make_settings(retention_file=f))
    assert cfg.source == str(f) and cfg.tiles_max_gb == 1 and cfg.disk_act_used == 0.8
    cut = retention.cutoffs(cfg, now=NOW)
    assert "track_points" not in cut and cut["observations"].startswith("2016-10-")
    for bad in ("tables:\n  api_keys: { keep_days: 1 }\n", "tables:\n  events: { keep_days: 0 }\n",
                "disk: { warn_used: 0.9, act_used: 0.8 }\n", "otra: 1\n", "tables:\n  events: { dias: 3 }\n"):
        f.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            retention.load(make_settings(retention_file=f))


def test_data_dir_file_is_found(make_settings):
    settings = make_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "retention.yaml").write_text("tables:\n  events: { keep_days: 30 }\n", encoding="utf-8")
    assert "events" in retention.cutoffs(retention.load(settings))


async def test_apply_prunes_store(make_settings, tmp_path):
    store = SQLiteStore(tmp_path / "r.sqlite3")
    await store.upsert_observations([Observation("om", "observed", "c:1.00,1.00", "t2m", "2000-01-01T00:00:00Z", 1.0)])
    await store.add_track_points([TrackPoint("aircraft", "a", "2000-01-01T00:00:00Z", 1, 1, "t")])
    removed = await retention.apply(store, retention.load(make_settings()))
    assert removed["track_points"] == 1 and "observations" not in removed
    assert (await store.stats())["observations"] == 1
    store.close()


def _tile(root, name, size, age_s):
    p = root / "gibs.x" / "2026-10-20" / "3" / "1" / f"{name}.tile"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    p.with_suffix(".ctype").write_text("image/png")
    t = time.time() - age_s
    os.utime(p, (t, t))
    return p


def test_tile_sweep_removes_oldest_first(tmp_path):
    root = tmp_path / "tiles"
    old, mid, new = _tile(root, "1", 100, 300), _tile(root, "2", 100, 200), _tile(root, "3", 100, 100)
    assert tilecache.cache_size(root) == 300
    res = tilecache.sweep(root, 150)
    assert res == {"bytes": 100, "removed": 2, "freed": 200}
    assert not old.exists() and not mid.exists() and new.exists() and not old.with_suffix(".ctype").exists()
    tilecache.sweep(root, 0)
    assert not any(root.iterdir())                       # carpetas vacías también fuera
    assert tilecache.sweep(tmp_path / "no-existe", 1) == {"bytes": 0, "removed": 0, "freed": 0}


@pytest.mark.parametrize(("used", "state"), [(0.5, "ok"), (0.8, "warn"), (0.92, "act"), (0.98, "critical")])
def test_disk_states(monkeypatch, tmp_path, used, state):
    total = 1000 * 1024 ** 3
    monkeypatch.setattr("dash_core.disk.shutil.disk_usage",
                        lambda p: Usage(total, int(total * used), total - int(total * used)))
    got = disk_state(tmp_path / "data" / "sub")           # la carpeta aún no existe: mira la más cercana
    assert got["state"] == state and got["ok"] is (state != "critical")


async def test_disk_watch_publishes_and_purges_when_full(monkeypatch, make_settings, tmp_path):
    settings = make_settings()
    store = SQLiteStore(tmp_path / "w.sqlite3")
    bus, seen = InProcessBus(), []

    async def on(p):
        seen.append(p)
    bus.subscribe("disk.state_changed", on)
    used = {"r": 0.5}
    total = 1000 * 1024 ** 3
    monkeypatch.setattr("dash_core.disk.shutil.disk_usage",
                        lambda p: Usage(total, int(total * used["r"]), total - int(total * used["r"])))
    watch = DiskWatch(settings, store, bus)
    assert (await watch())["state"] == "ok"
    from dash_core.store import Forecast
    await store.upsert_forecast_issue([Forecast("om", "ifs", "c:1.00,1.00", "t2m", "hourly", "2000-01-01T00:00:00Z",
                                                "2000-01-01T01:00:00Z", 5.0)])
    used["r"] = 0.95
    res = await watch()
    await bus.drain()
    assert res["state"] == "act" and res["removed"]["forecasts"] == 1
    assert [s["to"] for s in seen] == ["ok", "act"]
    assert (await watch())["state"] == "act"
    await bus.drain()
    assert len(seen) == 2                                # sin cambio de estado no se vuelve a publicar
    store.close()


def test_core_tasks_and_retention_route(make_settings):
    settings = make_settings()
    names = [t.name for t in core_tasks(settings, None, InProcessBus())]
    assert names == ["core.backup", "core.retention", "core.disk_watch"]
    app = make_app(settings)
    with TestClient(app) as client:
        body = client.get("/v1/retention").json()["data"]
        assert body["tables"]["track_points"]["keep_days"] == 30 and body["disk"]["state"] in ("ok", "warn", "act")
        assert "forecasts" in body["cutoffs_if_disk_full"] and body["tiles_bytes"] == 0
        assert client.get("/v1/ready").json()["data"]["checks"]["disk"]["state"] in ("ok", "warn", "act")
        tasks = {t["name"] for t in client.get("/v1/sources").json()["data"]["tasks"]}
        assert {"core.retention", "core.disk_watch"} <= tasks

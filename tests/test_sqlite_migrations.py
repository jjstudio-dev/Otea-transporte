"""Migraciones versionadas del almacén SQLite."""

import sqlite3

import pytest

from dash_core.store import Observation, SQLiteStore
from dash_core.store import sqlite_migrations as mig

LATEST = max(v for v, _ in mig.MIGRATIONS)
NEXT = LATEST + 1
FAKE_STEP = (NEXT, "CREATE TABLE extra_next (id INTEGER PRIMARY KEY, note TEXT);")


def _obs(n: int) -> list[Observation]:
    return [Observation("om", "reanalysis", "c:1.00,1.00", "t2m", f"2026-01-01T{h:02d}:00:00Z", float(h))
            for h in range(n)]


async def test_new_database_is_at_latest_version(tmp_path):
    s = SQLiteStore(tmp_path / "n.sqlite3")
    assert s.schema_version == max(v for v, _ in mig.MIGRATIONS)
    s.close()
    assert not list(tmp_path.glob("*.bak-*"))       # sin datos previos no hay copia


async def test_pending_step_applies_once_with_backup(tmp_path, monkeypatch):
    path = tmp_path / "d.sqlite3"
    s = SQLiteStore(path)
    await s.upsert_observations(_obs(5))
    s.close()

    monkeypatch.setattr(mig, "MIGRATIONS", [*mig.MIGRATIONS, FAKE_STEP])
    s = SQLiteStore(path)
    assert s.schema_version == NEXT
    assert (await s.stats())["observations"] == 5
    s._conn.execute("INSERT INTO extra_next (note) VALUES ('x')")
    s.close()
    backups = list(tmp_path.glob(f"d.sqlite3.bak-v{LATEST}-*"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as b:            # la copia es la base previa, sin la tabla nueva
        assert b.execute("SELECT count(*) FROM observations").fetchone()[0] == 5
        assert not b.execute("SELECT 1 FROM sqlite_master WHERE name='extra_next'").fetchone()

    s = SQLiteStore(path)                              # segunda apertura: nada pendiente, ni copia nueva
    assert s._conn.execute("SELECT count(*) FROM extra_next").fetchone()[0] == 1
    s.close()
    assert len(list(tmp_path.glob("d.sqlite3.bak-*"))) == 1


async def test_failed_step_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "f.sqlite3"
    SQLiteStore(path).close()
    original = list(mig.MIGRATIONS)
    monkeypatch.setattr(mig, "MIGRATIONS", [*original, (NEXT, "CREATE TABLE ok_t (a); SELECT * FROM no_existe;")])
    with pytest.raises(sqlite3.OperationalError):
        SQLiteStore(path)
    monkeypatch.setattr(mig, "MIGRATIONS", original)
    s = SQLiteStore(path)
    assert s.schema_version == LATEST
    assert not s._conn.execute("SELECT 1 FROM sqlite_master WHERE name='ok_t'").fetchone()
    s.close()


async def test_legacy_database_without_version_is_adopted_as_v1(tmp_path):
    """Una base de la v0.1 (sin schema_version) se adopta como v1, se copia y se migra hasta la última."""
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as c:                   # esquema v1 tal cual lo creaba la v0.1.0
        c.executescript(mig.KV_DDL + ";" + mig.V1_INITIAL)
        c.execute("INSERT INTO observations VALUES ('om','reanalysis','c:1.00,1.00','t2m','2026-01-01T00:00:00Z',"
                  "1.0,'ok','2026-01-01T00:00:00Z')")
    s = SQLiteStore(path)
    assert s.schema_version == LATEST and (await s.stats())["observations"] == 1
    assert await s.list_api_keys() == []
    s.close()
    assert len(list(tmp_path.glob("legacy.sqlite3.bak-v1-*"))) == 1


def test_newer_schema_than_code_refuses_to_open(tmp_path):
    path = tmp_path / "future.sqlite3"
    SQLiteStore(path).close()
    with sqlite3.connect(path) as c:
        c.execute("UPDATE kv SET value='99' WHERE key='schema_version'")
    with pytest.raises(RuntimeError, match="v99"):
        SQLiteStore(path)


def test_latest_forecast_uses_issue_index(tmp_path):
    """v6: la consulta por emisión no recorre todas las emisiones guardadas de la ubicación."""
    s = SQLiteStore(tmp_path / "i.sqlite3")
    plan = s._conn.execute(
        "EXPLAIN QUERY PLAN SELECT variable, valid_at, value FROM forecasts WHERE site_key=? AND model=?"
        " AND resolution=? AND issued_at=? AND variable IN (?, ?) AND valid_at >= ? AND valid_at <= ?"
        " ORDER BY valid_at",
        ["c:1.00,1.00", "icon", "hourly", "2026-01-01T00:00:00Z", "t2m", "rain",
         "2026-01-01T00:00:00Z", "2026-01-08T00:00:00Z"]).fetchall()
    s.close()
    assert any("idx_fc_issue" in row[3] for row in plan)

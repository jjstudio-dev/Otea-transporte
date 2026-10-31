"""Integración con servicios reales (pytest -m integration): PostgreSQL (DT_DB_*) y, si responde, Redis.

CI: job `integration` (imagen timescaledb-ha, con TimescaleDB y PostGIS). En local basta un PostgreSQL
cualquiera (p. ej. binarios portables con DT_DB_PORT=55432): las pruebas de extensiones se saltan solas.
La suite de contrato del almacén contra PostgreSQL está en test_store_contract.py (parámetro postgres).
"""

import asyncio
import os
import shutil

import pytest
from fastapi.testclient import TestClient

from dash_core.config import Settings
from dash_core.testing import make_app, make_registry

pytestmark = pytest.mark.integration
psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def pg_settings(make_settings):
    return make_settings(storage_backend="postgres")


@pytest.fixture
def conn():
    with psycopg.connect(Settings().db_dsn, autocommit=True) as c:
        yield c


def _extensions(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT extname FROM pg_extension").fetchall()}


def test_app_on_postgres_ready_and_flow(pg_settings):
    from dash_core.store import create_store
    store = create_store(pg_settings)
    app = make_app(pg_settings, make_registry(pg_settings, store=store))
    with TestClient(app) as client:
        ready = client.get("/v1/ready")
        assert ready.status_code == 200, ready.text
        checks = ready.json()["data"]["checks"]
        assert checks["store"]["backend"] == "postgres" and checks["store"]["schema_version"] >= 1
        for path in ("/v1/locations", "/v1/events", "/v1/sources", "/v1/retention"):
            assert client.get(path).status_code == 200, path
    store.close()


def test_schema_is_idempotent_and_versioned(conn):
    from dash_core.store.postgres import PostgresStore
    for _ in range(2):   # abrir dos veces no vuelve a migrar ni falla (advisory lock + IF NOT EXISTS)
        PostgresStore(Settings().db_dsn, max_size=1).close()
    version = conn.execute("SELECT value FROM kv WHERE key = 'schema_version'").fetchone()[0]
    assert version >= 1
    tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"observations", "forecasts", "events", "series_points", "track_points", "api_keys", "kv",
            "dt_clock"} <= tables


def test_timescale_features_when_available(conn):
    if "timescaledb" not in _extensions(conn):
        pytest.skip("servidor sin TimescaleDB (se valida en CI con timescaledb-ha)")
    hypertables = {r[0] for r in conn.execute("SELECT hypertable_name FROM timescaledb_information.hypertables")}
    assert {"observations", "forecasts", "track_points", "series_points"} <= hypertables
    jobs = {r[0] for r in conn.execute(
        "SELECT hypertable_name FROM timescaledb_information.jobs WHERE proc_name = 'policy_compression'")}
    assert {"observations", "forecasts", "track_points", "series_points"} <= jobs


def test_postgis_geometry_when_available(conn):
    if "postgis" not in _extensions(conn):
        pytest.skip("servidor sin PostGIS")
    cols = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name='events'")}
    assert "geom" in cols


async def test_backup_with_pg_dump(tmp_path):
    from dash_core.store.postgres import PostgresStore
    pg_bin = os.environ.get("DT_PG_BIN")
    if not (shutil.which("pg_dump") or pg_bin):
        pytest.skip("pg_dump no disponible (PATH o DT_PG_BIN)")
    store = PostgresStore(Settings().db_dsn, pg_bin=pg_bin, max_size=1)
    try:
        info = await store.backup(tmp_path / "dash-test.pgdump")
    finally:
        store.close()
    assert info["bytes"] > 0 and (tmp_path / "dash-test.pgdump").read_bytes()[:5] == b"PGDMP"


async def test_redis_streams_bus_real():
    redis = pytest.importorskip("redis.asyncio")
    from dash_core.bus import RedisStreamsBus
    client = redis.from_url(Settings().redis_url)
    try:
        await client.ping()
    except Exception:  # noqa: BLE001
        pytest.skip("Redis no disponible en DT_REDIS_URL")
    worker, api = RedisStreamsBus(client, origin="worker", block_ms=200), RedisStreamsBus(client, origin="api",
                                                                                           block_ms=200)
    got = []

    async def on(p):
        got.append(p)
    api.subscribe("events.*", on)
    api.start_reader()
    await asyncio.sleep(0.3)
    worker.publish("events.earthquake.created", {"source": "real"})
    await worker.drain()
    for _ in range(30):
        if got:
            break
        await asyncio.sleep(0.1)
    await api.stop_reader()
    await client.aclose()
    assert got == [{"source": "real"}]

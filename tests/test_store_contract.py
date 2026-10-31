"""Ejecuta la suite de contrato (store_contract.py) contra cada backend de almacén."""

import inspect

import pytest
from store_contract import (  # noqa: F401 - pytest recoge los tests importados
    test_alerts_upsert_query_supersede_and_changes,
    test_api_keys_lifecycle,
    test_changes_cursor_never_loses_or_repeats,
    test_copy_between_stores_roundtrip,
    test_events_upsert_near_and_timeline,
    test_forecast_issues_dedupe_latest_and_evolution,
    test_latest_forecast_skips_models_without_requested_variables,
    test_locations_crud,
    test_observations_idempotent_and_aggregation,
    test_prune_removes_only_older_rows,
    test_series_tracks_snapshots_kv_runs,
)

from dash_core.store import SQLiteStore, Store, cell_key

BACKENDS = [
    "sqlite",
    # PostgresStore (etapa E5) debe pasar la misma suite: pytest -m integration
    pytest.param("postgres", marks=pytest.mark.integration),
]


CONTRACT_TABLES = ("locations", "observations", "forecasts", "forecast_issues", "events", "series_points", "tracks",
                   "track_points", "ingest_runs", "snapshots", "api_keys", "alerts")


def postgres_store():
    """PostgresStore sobre DT_DB_* (CI: servicio db; local: p. ej. DT_DB_PORT=55432) con las tablas vacías."""
    pytest.importorskip("psycopg")
    from dash_core.config import Settings
    from dash_core.store.postgres import PostgresStore
    s = PostgresStore(Settings().db_dsn, max_size=2)
    with s._pool.connection() as conn:
        conn.execute(f"TRUNCATE {', '.join(CONTRACT_TABLES)} RESTART IDENTITY")
        conn.execute("DELETE FROM kv WHERE key NOT LIKE 'schema%'")  # conserva schema_version y features
    return s


@pytest.fixture(params=BACKENDS)
def store(request, tmp_path):
    s = SQLiteStore(tmp_path / "t.sqlite3") if request.param == "sqlite" else postgres_store()
    yield s
    s.close()


@pytest.fixture
def copy_target(tmp_path):
    """Destino de la prueba de copia: un SQLite vacío (con PostgreSQL de origen, la copia cruza de backend)."""
    s = SQLiteStore(tmp_path / "copia.sqlite3")
    yield s
    s.close()


def _protocol_methods() -> dict[str, inspect.Signature]:
    return {name: inspect.signature(fn) for name, fn in vars(Store).items()
            if callable(fn) and not name.startswith("_")}


def _postgres_class():
    pytest.importorskip("psycopg")
    from dash_core.store.postgres import PostgresStore
    return PostgresStore


@pytest.mark.parametrize("impl", [SQLiteStore, "postgres"])
def test_implements_store_protocol(impl, tmp_path):
    if impl == "postgres":   # firmas: no hace falta servidor
        impl = _postgres_class()
    else:
        s = impl(tmp_path / "p.sqlite3")
        try:
            assert isinstance(s, Store)
        finally:
            s.close()
    for name, expected in _protocol_methods().items():
        fn = getattr(impl, name)
        assert inspect.iscoroutinefunction(fn) == inspect.iscoroutinefunction(getattr(Store, name)), name
        got = inspect.signature(fn)
        assert list(got.parameters) == list(expected.parameters), f"{impl.__name__}.{name}: {got} != {expected}"
        for pname, p in expected.parameters.items():
            assert got.parameters[pname].kind == p.kind, f"{name}({pname})"
            assert got.parameters[pname].default == p.default, f"{name}({pname}) valor por defecto"


@pytest.mark.parametrize("impl", [SQLiteStore, "postgres"])
def test_protocol_covers_public_api(impl):
    """Todo método público del almacén forma parte del contrato (o es privado)."""
    impl = _postgres_class() if impl == "postgres" else impl
    public = {n for n, f in vars(impl).items() if callable(f) and not n.startswith("_")}
    assert public <= set(_protocol_methods()), public - set(_protocol_methods())


def test_cell_key_rounding():
    assert cell_key(40.41681, -3.70379) == "c:40.42,-3.70"
    assert cell_key(-0.004, 0.004) == "c:-0.00,0.00"

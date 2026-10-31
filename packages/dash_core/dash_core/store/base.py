"""Interfaz del almacén de historial.

Único contrato de almacenamiento para el core, las rutas y los plugins. `SQLiteStore` y el futuro
`PostgresStore` la implementan y pasan la misma suite de contrato (tests/store_contract.py).
Cambiarla es cambiar `core_api`: añadir un método sube el minor; quitarlo o cambiar su firma, el major.
"""

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .models import Alert, Event, Forecast, IngestResult, Observation, SeriesPoint, TrackPoint

BBox = tuple[float, float, float, float]

# Tablas que admite Store.prune (retención) y el instante por el que se purgan. En track_points
# también se borran los objetos (tracks) que se quedan sin puntos. El cursor de changes() no propaga purgas.
PRUNABLE: dict[str, str] = {
    "observations": "observed_at",
    "forecasts": "valid_at",
    "forecast_issues": "issued_at",
    "events": "coalesce(ended_at, updated_at, started_at)",
    "series_points": "at",
    "track_points": "at",
    "ingest_runs": "started_at",
    "snapshots": "expires_at",
    "alerts": "expires",
}
# Clave primaria de cada tabla purgable: se borra por lotes con (clave) IN (SELECT … LIMIT n)
PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "observations": ("source", "kind", "site_key", "variable", "observed_at"),
    "forecasts": ("source", "model", "site_key", "variable", "resolution", "issued_at", "valid_at"),
    "forecast_issues": ("source", "model", "site_key", "resolution", "issued_at"),
    "events": ("source", "external_id"),
    "series_points": ("series_key", "region", "kind", "at"),
    "track_points": ("object_type", "object_id", "at"),
    "ingest_runs": ("id",),
    "snapshots": ("source", "key"),
    "alerts": ("source", "external_id"),
}

# Copia entre almacenes (`dash-tiempo db copy`): tablas en orden de copia, su clave (la página
# avanza por ella) y sus columnas JSON. kv va sin las claves `schema_*`, que son de cada almacén.
COPY_TABLES: dict[str, tuple[str, ...]] = {
    "kv": ("key",),
    "locations": ("id",),
    "api_keys": ("id",),
    "tracks": ("object_type", "object_id"),
    **PRIMARY_KEYS,
}
JSON_COLUMNS: dict[str, tuple[str, ...]] = {
    "kv": ("value",), "locations": ("extra",), "api_keys": ("scopes",), "tracks": ("properties",),
    "events": ("geometry", "properties"), "snapshots": ("data",), "alerts": ("areas", "geometry", "properties"),
}


def copy_table(table: str) -> tuple[str, ...]:
    if table not in COPY_TABLES:
        raise ValueError(f"tabla desconocida: {table} (válidas: {', '.join(COPY_TABLES)})")
    return COPY_TABLES[table]


@runtime_checkable
class Store(Protocol):
    backend: str

    # ---------- infraestructura
    async def ping(self) -> dict: ...
    def close(self) -> None: ...
    async def stats(self) -> dict: ...
    async def backup(self, target: Path | str) -> dict: ...  # copia consistente en caliente (core_api 1.6)

    # ---------- ubicaciones
    async def add_location(self, *, name: str, lat: float, lon: float, country: str | None = None,
                           admin1: str | None = None, elevation_m: float | None = None, timezone: str = "UTC",
                           watch_radius_km: int = 300) -> dict: ...
    async def update_location(self, location_id: str, **fields: Any) -> None: ...
    async def list_locations(self) -> list[dict]: ...
    async def get_location(self, location_id: str) -> dict | None: ...
    async def delete_location(self, location_id: str) -> bool: ...

    # ---------- observaciones
    async def upsert_observations(self, rows: list[Observation]) -> IngestResult: ...
    async def latest_observations(self, site_key: str, *, kind: str | None = None) -> list[dict]: ...
    async def series(self, site_key: str, variable: str, *, start: str | None = None, end: str | None = None,
                     agg: str = "raw", stat: str = "avg", kind: str | None = None, source: str | None = None,
                     limit: int = 200000) -> list[dict]: ...
    async def top_values(self, site_key: str, variable: str, *, descending: bool = True, limit: int = 5,
                         kind: str | None = None) -> list[dict]: ...
    async def available_variables(self, site_key: str) -> list[dict]: ...

    # ---------- previsiones
    async def upsert_forecast_issue(self, rows: list[Forecast]) -> IngestResult: ...
    async def latest_forecast(self, site_key: str, variables: list[str], *, resolution: str = "hourly",
                              models: list[str] | None = None, start: str | None = None,
                              end: str | None = None) -> dict[str, dict]: ...
    async def forecast_evolution(self, site_key: str, variable: str, valid_at: str, *,
                                 resolution: str = "hourly", models: list[str] | None = None) -> list[dict]: ...
    async def forecast_issues(self, site_key: str) -> list[dict]: ...

    # ---------- eventos
    async def upsert_events(self, events: list[Event]) -> IngestResult: ...
    async def query_events(self, *, types: list[str] | None = None, bbox: BBox | None = None,
                           start: str | None = None, end: str | None = None, min_magnitude: float | None = None,
                           near: tuple[float, float, float] | None = None, sources: list[str] | None = None,
                           limit: int = 2000) -> list[dict]: ...
    async def events_timeline(self, *, bucket: str = "day", types: list[str] | None = None,
                              start: str | None = None, end: str | None = None,
                              bbox: BBox | None = None) -> list[dict]: ...
    async def event_stats(self) -> list[dict]: ...

    # ---------- series escalares
    async def upsert_series(self, points: list[SeriesPoint]) -> IngestResult: ...
    async def scalar_series(self, series_key: str, *, region: str | None = None, start: str | None = None,
                            end: str | None = None, agg: str = "raw", stat: str = "avg",
                            kind: str | None = None) -> list[dict]: ...
    async def list_series(self) -> list[dict]: ...

    # ---------- seguimiento
    async def add_track_points(self, points: list[TrackPoint],
                               labels: dict[tuple[str, str], dict] | None = None) -> IngestResult: ...
    async def trail(self, object_type: str, object_id: str, *, start: str | None = None,
                    limit: int = 5000) -> list[dict]: ...
    async def get_track(self, object_type: str, object_id: str) -> dict | None: ...
    async def prune_tracks(self) -> int: ...

    # ---------- retención (core_api 1.7): borra las filas de `table` anteriores a `before` (ISO UTC)
    async def prune(self, table: str, before: str) -> int: ...
    # Copia entre almacenes (core_api 1.9): filas tal cual (instantes ISO con Z, JSON decodificado),
    # ordenadas por COPY_TABLES[table] y a partir de la clave `after`. import_rows hace upsert y devuelve
    # cuántas filas escribió; count_rows cuenta lo que export_rows recorrería.
    async def export_rows(self, table: str, after: tuple | None = None, limit: int = 5000) -> list[dict]: ...
    async def import_rows(self, table: str, rows: list[dict]) -> int: ...
    async def count_rows(self, table: str) -> int: ...

    # ---------- avisos (C-CAPcore_api 1.8)
    async def upsert_alerts(self, alerts: list[Alert]) -> IngestResult: ...
    async def query_alerts(self, *, active_at: str | None = None, sources: list[str] | None = None,
                           min_severity: str | None = None, hazards: list[str] | None = None,
                           geocode: str | None = None, include_inactive: bool = False,
                           limit: int = 1000) -> list[dict]: ...
    async def supersede_alerts(self, source: str, keep: list[str]) -> int: ...

    # ---------- cambios para sincronizar por cursor (core_api 1.3)
    async def changes(self, dataset: str, *, after: list | None = None, limit: int = 1000,
                      key: str | None = None) -> tuple[list[dict], list | None, bool]: ...

    # ---------- ingestas
    async def start_run(self, source: str, product: str, trigger: str = "schedule") -> int: ...
    async def finish_run(self, run_id: int, result: IngestResult, *, status: str = "success", calls: int = 0,
                         error: str | None = None) -> None: ...
    async def recent_runs(self, *, source: str | None = None, limit: int = 100) -> list[dict]: ...
    async def source_summary(self) -> list[dict]: ...

    # ---------- instantáneas y clave-valor
    async def put_snapshot(self, source: str, key: str, data: Any, ttl_s: int) -> None: ...
    async def get_snapshot(self, source: str, key: str, *, allow_expired: bool = False) -> dict | None: ...
    async def kv_get(self, key: str) -> Any: ...
    async def kv_set(self, key: str, value: Any) -> None: ...

    # ---------- API keys (core_api 1.2). Solo hash del token; el token en claro nunca se guarda.
    async def add_api_key(self, *, name: str, token_hash: str, scopes: list[str],
                          rate_per_min: int | None = None) -> dict: ...
    async def list_api_keys(self) -> list[dict]: ...
    async def find_api_key(self, token_hash: str) -> dict | None: ...
    async def touch_api_key(self, key_id: str) -> None: ...
    async def revoke_api_key(self, key_id: str) -> bool: ...

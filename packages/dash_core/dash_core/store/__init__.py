from ..config import Settings
from .base import Store
from .models import (
    Alert,
    Event,
    Forecast,
    IngestResult,
    Observation,
    SeriesPoint,
    TrackPoint,
    cell_key,
    station_key,
)
from .sqlite import SQLiteStore

__all__ = ["Alert", "Event", "Forecast", "IngestResult", "Observation", "SQLiteStore", "SeriesPoint", "Store",
           "TrackPoint", "cell_key", "create_store", "station_key"]


def create_store(settings: Settings) -> Store:
    if settings.storage_backend == "sqlite":
        return SQLiteStore(settings.data_dir / "dash.sqlite3",
                           track_retention_days=settings.sqlite_track_retention_days)
    if settings.storage_backend == "postgres":  # PostgreSQL o TimescaleDB, extra [postgres]
        from .postgres import PostgresStore
        return PostgresStore(settings.db_dsn, track_retention_days=settings.sqlite_track_retention_days,
                             pg_bin=settings.pg_bin)
    raise ValueError(f"DT_STORAGE_BACKEND={settings.storage_backend!r} no válido: sqlite o postgres")

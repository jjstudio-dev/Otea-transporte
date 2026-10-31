"""Migraciones versionadas del almacén SQLite.

Cada paso es (versión, SQL) y se aplica una sola vez, en orden y en su propia transacción. La versión
aplicada se guarda en `kv['schema_version']`. Antes de migrar una base con datos se hace una copia.
Reglas: nunca edites un paso publicado; añade uno nuevo al final. El mismo cambio se replica en
infrastructure/migrations para TimescaleDB.
"""

PRAGMAS = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
"""

KV_DDL = "CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"

# v1: esquema inicial (el que tenían todas las instalaciones previas a la v0.2.0)
V1_INITIAL = """
CREATE TABLE IF NOT EXISTS locations (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, country TEXT, admin1 TEXT,
  lat REAL NOT NULL, lon REAL NOT NULL, elevation_m REAL, timezone TEXT NOT NULL DEFAULT 'UTC',
  site_key TEXT NOT NULL, watch_radius_km INTEGER NOT NULL DEFAULT 300,
  sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, extra TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS observations (
  source TEXT NOT NULL, kind TEXT NOT NULL, site_key TEXT NOT NULL, variable TEXT NOT NULL,
  observed_at TEXT NOT NULL, value REAL, quality TEXT NOT NULL DEFAULT 'ok', ingested_at TEXT NOT NULL,
  PRIMARY KEY (source, kind, site_key, variable, observed_at)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_obs_site ON observations (site_key, variable, observed_at);
CREATE TABLE IF NOT EXISTS forecasts (
  source TEXT NOT NULL, model TEXT NOT NULL, site_key TEXT NOT NULL, variable TEXT NOT NULL,
  resolution TEXT NOT NULL, issued_at TEXT NOT NULL, valid_at TEXT NOT NULL, value REAL,
  PRIMARY KEY (source, model, site_key, variable, resolution, issued_at, valid_at)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_fc_valid ON forecasts (site_key, variable, valid_at);
CREATE TABLE IF NOT EXISTS forecast_issues (
  source TEXT NOT NULL, model TEXT NOT NULL, site_key TEXT NOT NULL, resolution TEXT NOT NULL,
  issued_at TEXT NOT NULL, digest TEXT NOT NULL, n INTEGER NOT NULL,
  PRIMARY KEY (source, model, site_key, resolution, issued_at)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS events (
  source TEXT NOT NULL, external_id TEXT NOT NULL, type TEXT NOT NULL, origin TEXT NOT NULL,
  title TEXT, magnitude REAL, magnitude_unit TEXT, depth_km REAL, lat REAL, lon REAL,
  geometry TEXT, started_at TEXT NOT NULL, updated_at TEXT, ended_at TEXT, url TEXT,
  properties TEXT NOT NULL DEFAULT '{}', ingested_at TEXT NOT NULL,
  PRIMARY KEY (source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events (started_at);
CREATE INDEX IF NOT EXISTS idx_events_type ON events (type, started_at);
CREATE TABLE IF NOT EXISTS series_points (
  source TEXT NOT NULL, series_key TEXT NOT NULL, region TEXT NOT NULL, kind TEXT NOT NULL,
  at TEXT NOT NULL, value REAL, unit TEXT,
  PRIMARY KEY (series_key, region, kind, at)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS tracks (
  object_type TEXT NOT NULL, object_id TEXT NOT NULL, label TEXT, properties TEXT NOT NULL DEFAULT '{}',
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, last_source TEXT NOT NULL,
  PRIMARY KEY (object_type, object_id)
);
CREATE TABLE IF NOT EXISTS track_points (
  object_type TEXT NOT NULL, object_id TEXT NOT NULL, at TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL,
  alt_m REAL, heading_deg REAL, speed_ms REAL, source TEXT NOT NULL,
  PRIMARY KEY (object_type, object_id, at)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_track_points_at ON track_points (at);
CREATE TABLE IF NOT EXISTS ingest_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, product TEXT NOT NULL, trigger TEXT NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, read_count INTEGER DEFAULT 0,
  accepted_count INTEGER DEFAULT 0, duplicate_count INTEGER DEFAULT 0, rejected_count INTEGER DEFAULT 0,
  calls_made INTEGER DEFAULT 0, error TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_source ON ingest_runs (source, started_at);
CREATE TABLE IF NOT EXISTS snapshots (
  source TEXT NOT NULL, key TEXT NOT NULL, data TEXT NOT NULL, fetched_at TEXT NOT NULL, expires_at TEXT NOT NULL,
  PRIMARY KEY (source, key)
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
"""

# v2: API keys con scopes. Solo se guarda el hash SHA-256 del token.
V2_API_KEYS = """
CREATE TABLE IF NOT EXISTS api_keys (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, scopes TEXT NOT NULL,
  rate_per_min INTEGER, created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT
);
"""

# v3: marcas de cambio para sincronizar por cursor.
# Las marcas llevan microsegundos ('2026-10-20T12:00:00.000123Z') y crecen estrictamente entre escrituras,
# así un cambio en el mismo segundo que el cursor nunca se pierde. events.changed_at solo cambia cuando
# cambia algún dato; series_points.ingested_at, al insertar o cambiar el valor.
V3_SYNC = """
ALTER TABLE events ADD COLUMN changed_at TEXT;
UPDATE events SET changed_at = replace(ingested_at, 'Z', '.000000Z');
CREATE INDEX IF NOT EXISTS idx_events_changed ON events (changed_at, source, external_id);
ALTER TABLE series_points ADD COLUMN ingested_at TEXT;
UPDATE series_points SET ingested_at = replace(at, 'Z', '.000000Z');
CREATE INDEX IF NOT EXISTS idx_series_ingested ON series_points (ingested_at);
UPDATE observations SET ingested_at = replace(ingested_at, 'Z', '.000000Z') WHERE ingested_at NOT LIKE '%.%';
CREATE INDEX IF NOT EXISTS idx_obs_ingested ON observations (site_key, ingested_at);
"""

# v4 (E7, p95 < 300 ms): "lo último de cada variable" y el catálogo de variables sin recorrer todo el historial
V4_OBS_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_obs_kind ON observations (site_key, kind, variable, observed_at);
CREATE INDEX IF NOT EXISTS idx_obs_catalog ON observations (site_key, variable, kind, source, observed_at);
"""

# v5 (C-CAP): avisos oficiales CAP. areas/geometry/properties en JSON; changed_at para el cursor.
V5_ALERTS = """
CREATE TABLE IF NOT EXISTS alerts (
  source TEXT NOT NULL, external_id TEXT NOT NULL, event TEXT NOT NULL, severity TEXT NOT NULL,
  sent TEXT NOT NULL, expires TEXT NOT NULL, onset TEXT, status TEXT NOT NULL, msg_type TEXT NOT NULL,
  certainty TEXT, urgency TEXT, level TEXT, hazard TEXT, headline TEXT, description TEXT, instruction TEXT,
  language TEXT, sender TEXT, web TEXT, areas TEXT NOT NULL DEFAULT '[]', geometry TEXT,
  properties TEXT NOT NULL DEFAULT '{}', ingested_at TEXT NOT NULL, changed_at TEXT NOT NULL,
  PRIMARY KEY (source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_alerts_expires ON alerts (expires);
CREATE INDEX IF NOT EXISTS idx_alerts_changed ON alerts (changed_at, source, external_id);
"""

# v6 (p95 < 300 ms): latest_forecast pide una emisión concreta de cada modelo. La clave primaria empieza
# por source e idx_fc_valid no lleva modelo ni emisión, así que se recorrían todas las emisiones guardadas.
V6_FORECAST_ISSUE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_fc_issue ON forecasts (site_key, model, resolution, issued_at, variable, valid_at);
"""

MIGRATIONS: list[tuple[int, str]] = [
    (1, V1_INITIAL),
    (2, V2_API_KEYS),
    (3, V3_SYNC),
    (4, V4_OBS_INDEXES),
    (5, V5_ALERTS),
    (6, V6_FORECAST_ISSUE_INDEX),
]

"""Esquema PostgreSQL/TimescaleDB del almacén: mismo modelo que SQLite (sqlite_migrations.py).

Regla (igual que en SQLite): solo se **añaden** pasos al final de `MIGRATIONS`; nunca se edita uno publicado.
La versión aplicada va en `kv['schema_version']`. Las migraciones se aplican al abrir el almacén, bajo un
advisory lock (la API y el worker pueden arrancar a la vez), y también con `dash-tiempo db upgrade`.

`FEATURES` son pasos opcionales que solo se aplican si la extensión está disponible en el servidor
(imagen timescale/timescaledb-ha). Se aplican una vez y quedan anotados en `kv['schema_feature:<nombre>']`.
Sin ellas, PostgreSQL puro funciona igual (el almacén no depende de TimescaleDB ni de PostGIS).
"""

# v1: tablas del contrato Store, equivalentes a SQLite v1–v4 (instantes timestamptz, JSON en jsonb)
V1_INITIAL = """
CREATE TABLE IF NOT EXISTS kv (key text PRIMARY KEY, value jsonb NOT NULL, updated_at timestamptz NOT NULL);
-- Reloj de marcas de cambio: una fila; UPDATE ... RETURNING dentro de cada escritura serializa
-- a los escritores de todos los procesos y garantiza marcas estrictamente crecientes en orden de commit.
CREATE TABLE IF NOT EXISTS dt_clock (
  id boolean PRIMARY KEY DEFAULT true CHECK (id), last timestamptz NOT NULL
);
INSERT INTO dt_clock VALUES (true, '1970-01-01T00:00:00Z') ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS locations (
  id text PRIMARY KEY, name text NOT NULL, country text, admin1 text,
  lat double precision NOT NULL, lon double precision NOT NULL, elevation_m double precision,
  timezone text NOT NULL DEFAULT 'UTC', site_key text NOT NULL, watch_radius_km integer NOT NULL DEFAULT 300,
  sort_order integer NOT NULL DEFAULT 0, created_at timestamptz NOT NULL, extra jsonb NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS observations (
  source text NOT NULL, kind text NOT NULL, site_key text NOT NULL, variable text NOT NULL,
  observed_at timestamptz NOT NULL, value double precision, quality text NOT NULL DEFAULT 'ok',
  ingested_at timestamptz NOT NULL,
  PRIMARY KEY (source, kind, site_key, variable, observed_at)
);
CREATE INDEX IF NOT EXISTS idx_obs_site ON observations (site_key, variable, observed_at);
CREATE INDEX IF NOT EXISTS idx_obs_ingested ON observations (site_key, ingested_at);
CREATE INDEX IF NOT EXISTS idx_obs_kind ON observations (site_key, kind, variable, observed_at);
CREATE INDEX IF NOT EXISTS idx_obs_catalog ON observations (site_key, variable, kind, source, observed_at);
CREATE TABLE IF NOT EXISTS forecasts (
  source text NOT NULL, model text NOT NULL, site_key text NOT NULL, variable text NOT NULL,
  resolution text NOT NULL, issued_at timestamptz NOT NULL, valid_at timestamptz NOT NULL, value double precision,
  PRIMARY KEY (source, model, site_key, variable, resolution, issued_at, valid_at)
);
CREATE INDEX IF NOT EXISTS idx_fc_valid ON forecasts (site_key, variable, valid_at);
CREATE TABLE IF NOT EXISTS forecast_issues (
  source text NOT NULL, model text NOT NULL, site_key text NOT NULL, resolution text NOT NULL,
  issued_at timestamptz NOT NULL, digest text NOT NULL, n integer NOT NULL,
  PRIMARY KEY (source, model, site_key, resolution, issued_at)
);
CREATE TABLE IF NOT EXISTS events (
  source text NOT NULL, external_id text NOT NULL, type text NOT NULL, origin text NOT NULL,
  title text, magnitude double precision, magnitude_unit text, depth_km double precision,
  lat double precision, lon double precision, geometry jsonb,
  started_at timestamptz NOT NULL, updated_at timestamptz, ended_at timestamptz, url text,
  properties jsonb NOT NULL DEFAULT '{}', ingested_at timestamptz NOT NULL, changed_at timestamptz,
  PRIMARY KEY (source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events (started_at);
CREATE INDEX IF NOT EXISTS idx_events_type ON events (type, started_at);
CREATE INDEX IF NOT EXISTS idx_events_changed ON events (changed_at, source, external_id);
CREATE TABLE IF NOT EXISTS series_points (
  source text NOT NULL, series_key text NOT NULL, region text NOT NULL, kind text NOT NULL,
  at timestamptz NOT NULL, value double precision, unit text, ingested_at timestamptz,
  PRIMARY KEY (series_key, region, kind, at)
);
CREATE INDEX IF NOT EXISTS idx_series_ingested ON series_points (ingested_at);
CREATE TABLE IF NOT EXISTS tracks (
  object_type text NOT NULL, object_id text NOT NULL, label text, properties jsonb NOT NULL DEFAULT '{}',
  first_seen timestamptz NOT NULL, last_seen timestamptz NOT NULL, last_source text NOT NULL,
  PRIMARY KEY (object_type, object_id)
);
CREATE TABLE IF NOT EXISTS track_points (
  object_type text NOT NULL, object_id text NOT NULL, at timestamptz NOT NULL,
  lat double precision NOT NULL, lon double precision NOT NULL,
  alt_m double precision, heading_deg double precision, speed_ms double precision, source text NOT NULL,
  PRIMARY KEY (object_type, object_id, at)
);
CREATE INDEX IF NOT EXISTS idx_track_points_at ON track_points (at);
CREATE TABLE IF NOT EXISTS ingest_runs (
  id bigserial PRIMARY KEY, source text NOT NULL, product text NOT NULL, trigger text NOT NULL,
  started_at timestamptz NOT NULL, finished_at timestamptz, status text NOT NULL,
  read_count integer DEFAULT 0, accepted_count integer DEFAULT 0, duplicate_count integer DEFAULT 0,
  rejected_count integer DEFAULT 0, calls_made integer DEFAULT 0, error text
);
CREATE INDEX IF NOT EXISTS idx_runs_source ON ingest_runs (source, started_at);
CREATE TABLE IF NOT EXISTS snapshots (
  source text NOT NULL, key text NOT NULL, data jsonb NOT NULL,
  fetched_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
  PRIMARY KEY (source, key)
);
CREATE TABLE IF NOT EXISTS api_keys (
  id text PRIMARY KEY, name text NOT NULL, token_hash text NOT NULL UNIQUE, scopes jsonb NOT NULL,
  rate_per_min integer, created_at timestamptz NOT NULL, last_used_at timestamptz, revoked_at timestamptz
);
"""

# v2 (C-CAP): avisos oficiales CAP, equivalente a SQLite v5
V2_ALERTS = """
CREATE TABLE IF NOT EXISTS alerts (
  source text NOT NULL, external_id text NOT NULL, event text NOT NULL, severity text NOT NULL,
  sent timestamptz NOT NULL, expires timestamptz NOT NULL, onset timestamptz, status text NOT NULL,
  msg_type text NOT NULL, certainty text, urgency text, level text, hazard text, headline text, description text,
  instruction text, language text, sender text, web text, areas jsonb NOT NULL DEFAULT '[]', geometry jsonb,
  properties jsonb NOT NULL DEFAULT '{}', ingested_at timestamptz NOT NULL, changed_at timestamptz NOT NULL,
  PRIMARY KEY (source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_alerts_expires ON alerts (expires);
CREATE INDEX IF NOT EXISTS idx_alerts_changed ON alerts (changed_at, source, external_id);
"""

# v3: índice de latest_forecast por emisión, equivalente a SQLite v6
V3_FORECAST_ISSUE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_fc_issue ON forecasts (site_key, model, resolution, issued_at, variable, valid_at);
"""

MIGRATIONS: list[tuple[int, str]] = [
    (1, V1_INITIAL),
    (2, V2_ALERTS),
    (3, V3_FORECAST_ISSUE_INDEX),
]

# Opcional: hypertables con compresión. Las claves primarias ya incluyen la columna de tiempo.
# Sin validar con TimescaleDB real hasta que haya Docker (job integration de ci.yml).
TIMESCALE = """
CREATE EXTENSION IF NOT EXISTS timescaledb;
SELECT create_hypertable('observations', by_range('observed_at', INTERVAL '30 days'), migrate_data => true);
SELECT create_hypertable('forecasts', by_range('issued_at', INTERVAL '7 days'), migrate_data => true);
SELECT create_hypertable('series_points', by_range('at', INTERVAL '90 days'), migrate_data => true);
SELECT create_hypertable('track_points', by_range('at', INTERVAL '1 day'), migrate_data => true);
ALTER TABLE observations SET (timescaledb.compress, timescaledb.compress_segmentby = 'site_key, variable',
  timescaledb.compress_orderby = 'observed_at DESC');
SELECT add_compression_policy('observations', INTERVAL '14 days');
ALTER TABLE forecasts SET (timescaledb.compress, timescaledb.compress_segmentby = 'site_key, variable, model',
  timescaledb.compress_orderby = 'issued_at DESC, valid_at');
SELECT add_compression_policy('forecasts', INTERVAL '3 days');
ALTER TABLE series_points SET (timescaledb.compress, timescaledb.compress_segmentby = 'series_key, region',
  timescaledb.compress_orderby = 'at DESC');
SELECT add_compression_policy('series_points', INTERVAL '60 days');
ALTER TABLE track_points SET (timescaledb.compress, timescaledb.compress_segmentby = 'object_type, object_id',
  timescaledb.compress_orderby = 'at DESC');
SELECT add_compression_policy('track_points', INTERVAL '2 days');
"""

# Opcional: geometría PostGIS de los eventos (para consultas espaciales futuras, C-EVENTS/C-OGC)
POSTGIS = """
CREATE EXTENSION IF NOT EXISTS postgis;
ALTER TABLE events ADD COLUMN IF NOT EXISTS geom geometry(Point, 4326) GENERATED ALWAYS AS (
  CASE WHEN lat IS NOT NULL AND lon IS NOT NULL THEN ST_SetSRID(ST_MakePoint(lon, lat), 4326) END) STORED;
CREATE INDEX IF NOT EXISTS idx_events_geom ON events USING GIST (geom);
"""

FEATURES: list[tuple[str, str]] = [  # (extensión, SQL)
    ("timescaledb", TIMESCALE),
    ("postgis", POSTGIS),
]

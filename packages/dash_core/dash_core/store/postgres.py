"""Almacén de historial en PostgreSQL / TimescaleDB (perfil timescale).

Misma interfaz y misma suite de contrato que `SQLiteStore`. Pool síncrono de psycopg 3 y operaciones en
un hilo (`asyncio.to_thread`), igual que SQLite: funciona con cualquier bucle (también el Proactor de
Windows, que psycopg asíncrono no admite) y `close()` sigue siendo síncrono.

Los instantes se guardan como `timestamptz` y se devuelven como texto ISO UTC con 'Z', igual que SQLite:
con segundos, y con microsegundos en las marcas de cambio (`ingested_at`, `changed_at`) y si los hay.
Los JSON (`properties`, `geometry`, `data`, `kv`, `scopes`) van en `jsonb` y salen ya decodificados.
"""

import asyncio
import hashlib
import json
import logging
import math
import shutil
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ..timeutil import iso, parse_iso, utcnow
from . import postgres_migrations
from .base import JSON_COLUMNS, PRIMARY_KEYS, PRUNABLE, copy_table
from .models import SEVERITIES, Alert, Event, Forecast, IngestResult, Observation, SeriesPoint, TrackPoint
from .sqlite import haversine_km

log = logging.getLogger("dash_core.store")

_UNITS = {"hour": "hour", "day": "day", "month": "month", "year": "year"}
_STATS = {"avg": "avg", "min": "min", "max": "max", "sum": "sum", "count": "count"}
_MICRO = {"ingested_at", "changed_at"}   # marcas de cambio: siempre con microsegundos (cursores)
_MIGRATE_LOCK = 73_100_536              # pg_advisory_lock: una sola migración a la vez


def _fmt(key: str, value: datetime) -> str:
    v = value.astimezone(UTC)
    if key in _MICRO or v.microsecond:
        return v.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return v.strftime("%Y-%m-%dT%H:%M:%SZ")


def _render(row: dict) -> dict:
    return {k: _fmt(k, v) if isinstance(v, datetime) else v for k, v in row.items()}


def _iso_sql(column: str) -> str:
    """Instante ISO 'Z' formateado en PostgreSQL: en series largas, formatear en Python cuesta más que la consulta."""
    return f"to_char({column} AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"


def _bucket_sql(column: str, agg: str) -> str:
    return (f"to_char(date_trunc('{_UNITS[agg]}', {column} AT TIME ZONE 'UTC'),"
            " 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')")


def _ts(value: str | None) -> datetime | None:
    return parse_iso(value) if value else None


def _json(value: Any) -> Jsonb | None:
    return None if value is None else Jsonb(value)


class PostgresStore:
    backend = "postgres"

    def __init__(self, dsn: str, *, track_retention_days: int = 30, pg_bin: Path | str | None = None,
                 min_size: int = 1, max_size: int = 8):
        self.dsn = dsn
        self.track_retention_days = track_retention_days
        self.pg_bin = Path(pg_bin) if pg_bin else None
        self._pool = ConnectionPool(dsn, min_size=min_size, max_size=max_size, open=True,
                                    kwargs={"autocommit": True, "row_factory": dict_row,
                                            "options": "-c timezone=UTC"})
        try:
            self._migrate()
        except Exception:
            self._pool.close()
            raise

    # ------------------------------------------------------------------ esquema
    def _migrate(self) -> None:
        with self._pool.connection() as conn:
            conn.execute("SELECT pg_advisory_lock(%s)", (_MIGRATE_LOCK,))
            try:
                conn.execute("CREATE TABLE IF NOT EXISTS kv (key text PRIMARY KEY, value jsonb NOT NULL,"
                             " updated_at timestamptz NOT NULL)")
                current = self._version(conn)
                latest = max(v for v, _ in postgres_migrations.MIGRATIONS)
                if current > latest:
                    raise RuntimeError(f"La base está en el esquema v{current} y este código solo conoce hasta "
                                       f"v{latest}: actualiza Otea")
                for version, sql in postgres_migrations.MIGRATIONS:
                    if version <= current:
                        continue
                    if current > 0:
                        log.warning("migrando el esquema PostgreSQL de v%s a v%s (haz antes una copia con "
                                    "dash-tiempo backup si no la tienes)", current, version)
                    with conn.transaction():
                        conn.execute(sql)
                        self._kv_put(conn, "schema_version", version)
                    log.info("esquema PostgreSQL migrado a v%s", version)
                for extension, sql in postgres_migrations.FEATURES:
                    flag = f"schema_feature:{extension}"
                    if self._kv(conn, flag) or not conn.execute(
                            "SELECT 1 FROM pg_available_extensions WHERE name = %s", (extension,)).fetchone():
                        continue
                    try:
                        with conn.transaction():
                            conn.execute(sql)
                            self._kv_put(conn, flag, True)
                        log.info("extensión %s activada en el almacén", extension)
                    except Exception as exc:  # noqa: BLE001 - opcional: el almacén funciona sin ella
                        log.warning("no se pudo activar %s (%s); se sigue sin ella", extension, exc)
            finally:
                conn.execute("SELECT pg_advisory_unlock(%s)", (_MIGRATE_LOCK,))

    @staticmethod
    def _kv(conn, key: str) -> Any:
        row = conn.execute("SELECT value FROM kv WHERE key = %s", (key,)).fetchone()
        return row["value"] if row else None

    @staticmethod
    def _kv_put(conn, key: str, value: Any) -> None:
        conn.execute("INSERT INTO kv VALUES (%s, %s, now()) ON CONFLICT (key) DO UPDATE"
                     " SET value = excluded.value, updated_at = excluded.updated_at", (key, Jsonb(value)))

    def _version(self, conn) -> int:
        return int(self._kv(conn, "schema_version") or 0)

    @property
    def schema_version(self) -> int:
        with self._pool.connection() as conn:
            return self._version(conn)

    # ------------------------------------------------------------------ infraestructura
    async def _run(self, fn, *args):
        return await asyncio.to_thread(self._with_conn, fn, *args)

    def _with_conn(self, fn, *args):
        with self._pool.connection() as conn:
            return fn(conn, *args)

    def _query(self, sql: str, params: Any = ()) -> list[dict]:
        def _q(conn):
            return [_render(r) for r in conn.execute(sql, params).fetchall()]
        return self._with_conn(_q)

    async def _rows(self, sql: str, params: Any = ()) -> list[dict]:
        return await asyncio.to_thread(self._query, sql, params)

    @staticmethod
    def _stamp(conn) -> datetime:
        """Marca de cambio estrictamente creciente entre procesos. Llamar dentro de la transacción de escritura:
        el bloqueo de la fila de dt_clock dura hasta el commit, así el orden de las marcas es el de los commits."""
        return conn.execute("UPDATE dt_clock SET last = greatest(clock_timestamp(), last + interval '1 microsecond')"
                            " RETURNING last").fetchone()["last"]

    async def ping(self) -> dict:
        def _ping(conn):
            version = conn.execute("SHOW server_version").fetchone()["server_version"]
            ext = [r["extname"] for r in conn.execute(
                "SELECT extname FROM pg_extension WHERE extname IN ('timescaledb', 'postgis') ORDER BY 1")]
            return {"ok": True, "backend": "postgres", "version": version, "schema_version": self._version(conn),
                    "extensions": ext}
        return await self._run(_ping)

    def close(self) -> None:
        self._pool.close()

    # ------------------------------------------------------------------ ubicaciones
    async def add_location(self, *, name: str, lat: float, lon: float, country: str | None = None,
                           admin1: str | None = None, elevation_m: float | None = None,
                           timezone: str = "UTC", watch_radius_km: int = 300) -> dict:
        from .models import cell_key

        loc = {"id": uuid.uuid4().hex[:12], "name": name, "country": country, "admin1": admin1,
               "lat": round(lat, 5), "lon": round(lon, 5), "elevation_m": elevation_m, "timezone": timezone,
               "site_key": cell_key(lat, lon), "watch_radius_km": watch_radius_km, "created_at": iso(utcnow())}

        def _add(conn):
            with conn.transaction():
                n = conn.execute("SELECT count(*) AS n FROM locations").fetchone()["n"]
                conn.execute(
                    "INSERT INTO locations (id, name, country, admin1, lat, lon, elevation_m, timezone, site_key,"
                    " watch_radius_km, sort_order, created_at) VALUES (%(id)s, %(name)s, %(country)s, %(admin1)s,"
                    " %(lat)s, %(lon)s, %(elevation_m)s, %(timezone)s, %(site_key)s, %(watch_radius_km)s,"
                    " %(sort_order)s, %(created_at)s)", {**loc, "sort_order": n})
        await self._run(_add)
        return await self.get_location(loc["id"])       # la fila completa, igual que get_location

    async def update_location(self, location_id: str, **fields: Any) -> None:
        allowed = {"name", "country", "admin1", "elevation_m", "timezone", "watch_radius_km", "sort_order"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        sql = "UPDATE locations SET " + ", ".join(f"{k} = %({k})s" for k in sets) + " WHERE id = %(id)s"
        await self._run(lambda conn: conn.execute(sql, {**sets, "id": location_id}))

    async def list_locations(self) -> list[dict]:
        return await self._rows("SELECT * FROM locations ORDER BY sort_order, created_at")

    async def get_location(self, location_id: str) -> dict | None:
        rows = await self._rows("SELECT * FROM locations WHERE id = %s", (location_id,))
        return rows[0] if rows else None

    async def delete_location(self, location_id: str) -> bool:
        return await self._run(lambda conn: conn.execute("DELETE FROM locations WHERE id = %s",
                                                         (location_id,)).rowcount > 0)

    # ------------------------------------------------------------------ observaciones
    async def upsert_observations(self, rows: list[Observation]) -> IngestResult:
        valid = [o for o in rows if o.value is not None]

        def _write(conn):
            if not valid:
                return 0
            with conn.transaction():
                now = self._stamp(conn)
                with conn.cursor() as cur:
                    cur.executemany("INSERT INTO observations VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
                                    " ON CONFLICT DO NOTHING",
                                    [(o.source, o.kind, o.site_key, o.variable, o.observed_at, o.value, o.quality,
                                      now) for o in valid])
                    return max(cur.rowcount, 0)
        inserted = await self._run(_write)
        return IngestResult(read=len(rows), accepted=inserted, duplicates=len(valid) - inserted,
                            rejected=len(rows) - len(valid))

    async def latest_observations(self, site_key: str, *, kind: str | None = None) -> list[dict]:
        k, k2 = ("AND kind = %(kind)s", "AND o.kind = %(kind)s") if kind else ("", "")
        sql = ("SELECT o.* FROM observations o JOIN (SELECT variable, kind, max(observed_at) AS m FROM observations"
               f" WHERE site_key = %(site)s {k} GROUP BY variable, kind) l ON o.variable = l.variable"
               f" AND o.kind = l.kind AND o.observed_at = l.m WHERE o.site_key = %(site)s {k2}")
        return await self._rows(sql, {"site": site_key, "kind": kind})

    async def series(self, site_key: str, variable: str, *, start: str | None = None, end: str | None = None,
                     agg: str = "raw", stat: str = "avg", kind: str | None = None,
                     source: str | None = None, limit: int = 200_000) -> list[dict]:
        where = ["site_key = %s", "variable = %s", "quality <> 'rejected'"]
        params: list[Any] = [site_key, variable]
        for cond, val in (("observed_at >= %s", start), ("observed_at <= %s", end), ("kind = %s", kind),
                          ("source = %s", source)):
            if val:
                where.append(cond)
                params.append(val)
        w = " AND ".join(where)
        if agg == "raw":
            sql = (f"SELECT {_iso_sql('observed_at')} AS t, value AS v FROM observations WHERE {w}"
                   " ORDER BY observed_at LIMIT %s")
        else:
            sql = (f"SELECT {_bucket_sql('observed_at', agg)} AS t, {_STATS[stat]}(value) AS v, count(*) AS n"
                   f" FROM observations WHERE {w} GROUP BY 1 ORDER BY 1 LIMIT %s")
        return await self._rows(sql, [*params, limit])

    async def top_values(self, site_key: str, variable: str, *, descending: bool = True, limit: int = 5,
                         kind: str | None = None) -> list[dict]:
        sql = ("SELECT observed_at AS t, value AS v, kind, source FROM observations WHERE site_key=%s"
               " AND variable=%s AND quality <> 'rejected'" + (" AND kind=%s" if kind else "")
               + f" ORDER BY value {'DESC' if descending else 'ASC'} LIMIT %s")
        return await self._rows(sql, [site_key, variable, *([kind] if kind else []), limit])

    async def available_variables(self, site_key: str) -> list[dict]:
        return await self._rows("SELECT variable, kind, source, count(*) AS n, min(observed_at) AS first,"
                                " max(observed_at) AS last FROM observations WHERE site_key = %s"
                                " GROUP BY variable, kind, source ORDER BY variable", (site_key,))

    # ------------------------------------------------------------------ previsiones
    async def upsert_forecast_issue(self, rows: list[Forecast]) -> IngestResult:
        """Guarda una emisión completa si cambió respecto a la última (mismo resumen que SQLite)."""
        if not rows:
            return IngestResult()
        groups: dict[tuple, list[Forecast]] = {}
        for f in rows:
            groups.setdefault((f.source, f.model, f.site_key, f.resolution, f.issued_at), []).append(f)

        def _write(conn):
            result = IngestResult()
            for (source, model, site, res, issued), items in groups.items():
                result.read += len(items)
                payload = sorted((f.variable, f.valid_at, f.value) for f in items)
                digest = hashlib.sha1(json.dumps(payload).encode()).hexdigest()
                last = conn.execute(
                    "SELECT digest FROM forecast_issues WHERE source=%s AND model=%s AND site_key=%s AND resolution=%s"
                    " ORDER BY issued_at DESC LIMIT 1", (source, model, site, res)).fetchone()
                if last and last["digest"] == digest:
                    result.duplicates += len(items)
                    continue
                with conn.transaction(), conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO forecasts VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT"
                        " (source, model, site_key, variable, resolution, issued_at, valid_at)"
                        " DO UPDATE SET value = excluded.value",
                        [(f.source, f.model, f.site_key, f.variable, f.resolution, f.issued_at, f.valid_at, f.value)
                         for f in items])
                    cur.execute("INSERT INTO forecast_issues VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT"
                                " (source, model, site_key, resolution, issued_at)"
                                " DO UPDATE SET digest = excluded.digest, n = excluded.n",
                                (source, model, site, res, issued, digest, len(items)))
                result.accepted += len(items)
            return result
        return await self._run(_write)

    async def latest_forecast(self, site_key: str, variables: list[str], *, resolution: str = "hourly",
                              models: list[str] | None = None, start: str | None = None,
                              end: str | None = None) -> dict[str, dict]:
        def _q(conn):
            sql = ("SELECT model, max(issued_at) AS issued FROM forecast_issues WHERE site_key=%s AND resolution=%s"
                   + (" AND model = ANY(%s)" if models else "") + " GROUP BY model")
            issues = conn.execute(sql, [site_key, resolution, *([models] if models else [])]).fetchall()
            out: dict[str, dict] = {}
            for row in issues:
                where = ["site_key=%s", "model=%s", "resolution=%s", "issued_at=%s", "variable = ANY(%s)"]
                params: list[Any] = [site_key, row["model"], resolution, row["issued"], variables]
                if start:
                    where.append("valid_at >= %s")
                    params.append(start)
                if end:
                    where.append("valid_at <= %s")
                    params.append(end)
                series: dict[str, list] = {v: [] for v in variables}
                for r in conn.execute(f"SELECT variable, valid_at, value FROM forecasts WHERE {' AND '.join(where)}"
                                      " ORDER BY valid_at", params):
                    series[r["variable"]].append([_fmt("valid_at", r["valid_at"]), r["value"]])
                if any(series.values()):
                    out[row["model"]] = {"issued_at": _fmt("issued_at", row["issued"]), "series": series}
            return out
        return await self._run(_q)

    async def forecast_evolution(self, site_key: str, variable: str, valid_at: str, *,
                                 resolution: str = "hourly", models: list[str] | None = None) -> list[dict]:
        sql = ("SELECT model, issued_at, value FROM forecasts WHERE site_key=%s AND variable=%s AND valid_at=%s"
               " AND resolution=%s" + (" AND model = ANY(%s)" if models else "") + " ORDER BY model, issued_at")
        return await self._rows(sql, [site_key, variable, valid_at, resolution, *([models] if models else [])])

    async def forecast_issues(self, site_key: str) -> list[dict]:
        return await self._rows("SELECT model, resolution, count(*) AS issues, max(issued_at) AS last"
                                " FROM forecast_issues WHERE site_key=%s GROUP BY model, resolution ORDER BY model",
                                (site_key,))

    # ------------------------------------------------------------------ eventos
    _EVENT_COLS = ("source", "external_id", "type", "origin", "title", "magnitude", "magnitude_unit", "depth_km",
                   "lat", "lon", "geometry", "started_at", "updated_at", "ended_at", "url", "properties")
    _EVENT_SELECT = ", ".join((*_EVENT_COLS, "ingested_at", "changed_at"))   # sin geom (PostGIS)

    async def upsert_events(self, events: list[Event]) -> IngestResult:
        """Inserta o actualiza. changed_at solo cambia si cambia algún dato (sincronización por cursor)."""
        cols = self._EVENT_COLS
        data = {(e.source, e.external_id): (e.source, e.external_id, e.type, e.origin, e.title, e.magnitude,
                                            e.magnitude_unit, e.depth_km, e.lat, e.lon, e.geometry or None,
                                            _ts(e.started_at), _ts(e.updated_at), _ts(e.ended_at), e.url,
                                            e.properties or {}) for e in events}

        def _write(conn):
            keys = list(data)
            existing: dict[tuple, tuple] = {}
            # Todo dentro de la transacción y tras la marca: el bloqueo de dt_clock serializa a los procesos,
            # así dos ingestas del mismo evento no chocan con la clave primaria
            with conn.transaction(), conn.cursor() as cur:
                now = self._stamp(conn)
                for i in range(0, len(keys), 1000):
                    chunk = keys[i:i + 1000]
                    for r in conn.execute(f"SELECT {', '.join(cols)} FROM events WHERE (source, external_id) IN"
                                          " (SELECT * FROM unnest(%s::text[], %s::text[]))",
                                          ([k[0] for k in chunk], [k[1] for k in chunk])):
                        existing[(r["source"], r["external_id"])] = tuple(r[c] for c in cols)
                new = [row for key, row in data.items() if key not in existing]
                changed = [row for key, row in data.items() if key in existing and existing[key] != row]
                ingested = utcnow().replace(microsecond=0)

                def db(row):
                    return (*row[:10], _json(row[10]), *row[11:15], Jsonb(row[15]))
                if new:
                    cur.executemany(f"INSERT INTO events ({', '.join(cols)}, ingested_at, changed_at)"
                                    f" VALUES ({', '.join(['%s'] * (len(cols) + 2))})",
                                    [(*db(row), ingested, now) for row in new])
                if changed:
                    cur.executemany(f"UPDATE events SET {', '.join(f'{c}=%s' for c in cols[2:])}, changed_at=%s"
                                    " WHERE source=%s AND external_id=%s",
                                    [(*db(row)[2:], now, row[0], row[1]) for row in changed])
            changes = ([{"kind": "event", "op": "created", "source": r[0], "external_id": r[1], "type": r[2]}
                        for r in new]
                       + [{"kind": "event", "op": "updated", "source": r[0], "external_id": r[1], "type": r[2]}
                          for r in changed])
            return IngestResult(read=len(events), accepted=len(new), duplicates=len(data) - len(new),
                                updated=len(changed), changes=changes)
        return await self._run(_write)

    async def query_events(self, *, types: list[str] | None = None,
                           bbox: tuple[float, float, float, float] | None = None,
                           start: str | None = None, end: str | None = None, min_magnitude: float | None = None,
                           near: tuple[float, float, float] | None = None, sources: list[str] | None = None,
                           limit: int = 2000) -> list[dict]:
        where, params = ["true"], []
        if types:
            where.append("type = ANY(%s)")
            params.append(types)
        if sources:
            where.append("source = ANY(%s)")
            params.append(sources)
        if start:
            where.append("started_at >= %s")
            params.append(start)
        if end:
            where.append("started_at <= %s")
            params.append(end)
        if min_magnitude is not None:
            where.append("magnitude >= %s")
            params.append(min_magnitude)
        if near:
            lat, lon, radius_km = near
            dlat = radius_km / 111.0
            dlon = radius_km / max(111.0 * math.cos(math.radians(lat)), 1e-6)
            bbox = (lon - dlon, lat - dlat, lon + dlon, lat + dlat)
        if bbox:
            w, s, e, n = bbox
            where.append("lat BETWEEN %s AND %s AND lon BETWEEN %s AND %s")
            params += [s, n, w, e]
        sql = (f"SELECT {self._EVENT_SELECT} FROM events WHERE {' AND '.join(where)}"
               " ORDER BY started_at DESC LIMIT %s")
        rows = await self._rows(sql, [*params, limit * (3 if near else 1)])
        if near:
            lat, lon, radius_km = near
            rows = [r for r in rows if r["lat"] is not None
                    and (r.setdefault("distance_km", round(haversine_km(lat, lon, r["lat"], r["lon"]), 1))
                         <= radius_km)][:limit]
        return rows

    async def events_timeline(self, *, bucket: str = "day", types: list[str] | None = None,
                              start: str | None = None, end: str | None = None,
                              bbox: tuple[float, float, float, float] | None = None) -> list[dict]:
        where, params = ["true"], []
        if types:
            where.append("type = ANY(%s)")
            params.append(types)
        if start:
            where.append("started_at >= %s")
            params.append(start)
        if end:
            where.append("started_at <= %s")
            params.append(end)
        if bbox:
            w, s, e, n = bbox
            where.append("lat BETWEEN %s AND %s AND lon BETWEEN %s AND %s")
            params += [s, n, w, e]
        sql = (f"SELECT {_bucket_sql('started_at', bucket)} AS t, type, count(*) AS n, max(magnitude) AS max_mag"
               f" FROM events WHERE {' AND '.join(where)} GROUP BY 1, 2 ORDER BY 1")
        return await self._rows(sql, params)

    async def event_stats(self) -> list[dict]:
        return await self._rows("SELECT source, type, count(*) AS n, min(started_at) AS first,"
                                " max(started_at) AS last FROM events GROUP BY source, type ORDER BY n DESC")

    # ------------------------------------------------------------------ avisos (C-CAP)
    _ALERT_COLS = ("source", "external_id", "event", "severity", "sent", "expires", "onset", "status", "msg_type",
                   "certainty", "urgency", "level", "hazard", "headline", "description", "instruction", "language",
                   "sender", "web", "areas", "geometry", "properties")
    _ALERT_JSON = {19, 20, 21}  # areas, geometry, properties

    async def upsert_alerts(self, alerts: list[Alert]) -> IngestResult:
        """Mismo contrato que SQLiteStore.upsert_alerts: changed_at solo cambia si cambia algún dato."""
        cols = self._ALERT_COLS
        data = {(a.source, a.external_id): (
            a.source, a.external_id, a.event, a.severity, _ts(a.sent), _ts(a.expires), _ts(a.onset), a.status,
            a.msg_type, a.certainty, a.urgency, a.level, a.hazard, a.headline, a.description, a.instruction,
            a.language, a.sender, a.web, a.areas or [], a.geometry or None, a.properties or {}) for a in alerts}

        def db(row):
            return tuple(_json(v) if i in self._ALERT_JSON else v for i, v in enumerate(row))

        def _write(conn):
            keys = list(data)
            existing: dict[tuple, tuple] = {}
            with conn.transaction(), conn.cursor() as cur:
                now = self._stamp(conn)
                for i in range(0, len(keys), 1000):
                    chunk = keys[i:i + 1000]
                    for r in conn.execute(f"SELECT {', '.join(cols)} FROM alerts WHERE (source, external_id) IN"
                                          " (SELECT * FROM unnest(%s::text[], %s::text[]))",
                                          ([k[0] for k in chunk], [k[1] for k in chunk])):
                        existing[(r["source"], r["external_id"])] = tuple(r[c] for c in cols)
                new = [row for key, row in data.items() if key not in existing]
                changed = [row for key, row in data.items() if key in existing and existing[key] != row]
                ingested = utcnow().replace(microsecond=0)
                if new:
                    cur.executemany(f"INSERT INTO alerts ({', '.join(cols)}, ingested_at, changed_at)"
                                    f" VALUES ({', '.join(['%s'] * (len(cols) + 2))})",
                                    [(*db(row), ingested, now) for row in new])
                if changed:
                    cur.executemany(f"UPDATE alerts SET {', '.join(f'{c}=%s' for c in cols[2:])}, changed_at=%s"
                                    " WHERE source=%s AND external_id=%s",
                                    [(*db(row)[2:], now, row[0], row[1]) for row in changed])
            changes = [{"kind": "alert", "op": op, "source": r[0], "external_id": r[1], "severity": r[3],
                        "level": r[11], "hazard": r[12]} for op, rows in (("created", new), ("updated", changed))
                       for r in rows]
            return IngestResult(read=len(alerts), accepted=len(new), duplicates=len(data) - len(new),
                                updated=len(changed), changes=changes)
        return await self._run(_write)

    async def query_alerts(self, *, active_at: str | None = None, sources: list[str] | None = None,
                           min_severity: str | None = None, hazards: list[str] | None = None,
                           geocode: str | None = None, include_inactive: bool = False,
                           limit: int = 1000) -> list[dict]:
        where, params = ["true"], []
        if not include_inactive:
            where += ["status = 'actual'", "expires > %s"]
            params.append(active_at or iso(utcnow()))
        if sources:
            where.append("source = ANY(%s)")
            params.append(sources)
        if hazards:
            where.append("hazard = ANY(%s)")
            params.append(hazards)
        if min_severity:
            where.append("severity = ANY(%s)")
            params.append(list(SEVERITIES[SEVERITIES.index(min_severity):]))
        if geocode:
            where.append("EXISTS (SELECT 1 FROM jsonb_array_elements(areas) a, jsonb_each_text(a->'geocodes') g"
                         " WHERE g.value = %s)")
            params.append(geocode)
        rank = "CASE severity " + " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(SEVERITIES)) + " END"
        sql = (f"SELECT * FROM alerts WHERE {' AND '.join(where)} ORDER BY {rank} DESC, coalesce(onset, sent),"
               " external_id LIMIT %s")
        return await self._rows(sql, [*params, limit])

    async def supersede_alerts(self, source: str, keep: list[str]) -> int:
        def _sup(conn):
            with conn.transaction():
                now = self._stamp(conn)
                return conn.execute("UPDATE alerts SET status='superseded', changed_at=%s WHERE source=%s AND"
                                    " status='actual' AND expires > now() AND NOT (external_id = ANY(%s))",
                                    (now, source, list(keep))).rowcount
        return await self._run(_sup)

    # ------------------------------------------------------------------ series escalares
    async def upsert_series(self, points: list[SeriesPoint]) -> IngestResult:
        """Inserta o actualiza el valor; ingested_at solo cambia si el valor es nuevo o distinto."""
        def _write(conn):
            if not points:
                return 0
            with conn.transaction(), conn.cursor() as cur:
                now = self._stamp(conn)
                cur.executemany(
                    "INSERT INTO series_points (source, series_key, region, kind, at, value, unit, ingested_at)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (series_key, region, kind, at)"
                    " DO UPDATE SET value=excluded.value, unit=excluded.unit, source=excluded.source,"
                    " ingested_at=excluded.ingested_at WHERE series_points.value IS DISTINCT FROM excluded.value"
                    " OR series_points.unit IS DISTINCT FROM excluded.unit",
                    [(p.source, p.series_key, p.region, p.kind, p.at, p.value, p.unit, now) for p in points])
                return max(cur.rowcount, 0)
        changed = await self._run(_write)
        by_key: dict[tuple[str, str], int] = {}
        for p in points:
            by_key[(p.series_key, p.region)] = by_key.get((p.series_key, p.region), 0) + 1
        changes = [{"kind": "series", "series_key": k, "region": r, "count": n} for (k, r), n in by_key.items()]
        return IngestResult(read=len(points), accepted=changed, duplicates=len(points) - changed,
                            changes=changes if changed else [])

    async def scalar_series(self, series_key: str, *, region: str | None = None, start: str | None = None,
                            end: str | None = None, agg: str = "raw", stat: str = "avg",
                            kind: str | None = None) -> list[dict]:
        where, params = ["series_key = %s"], [series_key]
        for cond, val in (("region = %s", region), ("at >= %s", start), ("at <= %s", end), ("kind = %s", kind)):
            if val:
                where.append(cond)
                params.append(val)
        w = " AND ".join(where)
        if agg == "raw":
            sql = f"SELECT at AS t, value AS v, region, kind, source FROM series_points WHERE {w} ORDER BY at"
        else:
            sql = (f"SELECT {_bucket_sql('at', agg)} AS t, {_STATS[stat]}(value) AS v, region, kind,"
                   f" max(source) AS source FROM series_points WHERE {w} GROUP BY 1, region, kind ORDER BY 1")
        return await self._rows(sql, params)

    async def list_series(self) -> list[dict]:
        return await self._rows("SELECT series_key, region, kind, max(source) AS source, max(unit) AS unit,"
                                " count(*) AS n, min(at) AS first, max(at) AS last FROM series_points"
                                " GROUP BY series_key, region, kind ORDER BY series_key")

    # ------------------------------------------------------------------ seguimiento
    async def add_track_points(self, points: list[TrackPoint], labels: dict[tuple[str, str], dict] | None = None
                               ) -> IngestResult:
        now = utcnow().replace(microsecond=0)
        data = [(p.object_type, p.object_id, p.at, p.lat, p.lon, p.alt_m, p.heading_deg, p.speed_ms, p.source)
                for p in points]

        def _write(conn):
            n = 0
            with conn.transaction(), conn.cursor() as cur:
                if data:
                    cur.executemany("INSERT INTO track_points VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                                    " ON CONFLICT DO NOTHING", data)
                    n = max(cur.rowcount, 0)
                if labels:
                    cur.executemany(
                        "INSERT INTO tracks VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (object_type, object_id)"
                        " DO UPDATE SET label=coalesce(excluded.label, tracks.label), properties=excluded.properties,"
                        " last_seen=excluded.last_seen, last_source=excluded.last_source",
                        [(t, i, meta.get("label"), Jsonb(meta.get("properties", {})), now, now,
                          meta.get("source", "")) for (t, i), meta in labels.items()])
            return n
        inserted = await self._run(_write)
        types = sorted({p.object_type for p in points})
        changes = [{"kind": "track", "object_type": t, "count": sum(1 for p in points if p.object_type == t)}
                   for t in types] if inserted else []
        return IngestResult(read=len(data), accepted=inserted, duplicates=len(data) - inserted, changes=changes)

    async def trail(self, object_type: str, object_id: str, *, start: str | None = None,
                    limit: int = 5000) -> list[dict]:
        sql = ("SELECT at, lat, lon, alt_m, heading_deg, speed_ms, source FROM track_points WHERE object_type=%s"
               " AND object_id=%s" + (" AND at >= %s" if start else "") + " ORDER BY at LIMIT %s")
        return await self._rows(sql, [object_type, object_id, *([start] if start else []), limit])

    async def get_track(self, object_type: str, object_id: str) -> dict | None:
        rows = await self._rows("SELECT * FROM tracks WHERE object_type=%s AND object_id=%s", (object_type, object_id))
        return rows[0] if rows else None

    async def prune_tracks(self) -> int:
        if self.track_retention_days <= 0:
            return 0
        return await self.prune("track_points", iso(utcnow() - timedelta(days=self.track_retention_days)))

    PRUNE_BATCH = 5000

    async def prune(self, table: str, before: str) -> int:
        if table not in PRUNABLE:
            raise ValueError(f"tabla sin retención: {table} (válidas: {', '.join(PRUNABLE)})")
        pk = ", ".join(PRIMARY_KEYS[table])
        sql = (f"DELETE FROM {table} WHERE ({pk}) IN (SELECT {pk} FROM {table} WHERE {PRUNABLE[table]} < %s"
               f" LIMIT {self.PRUNE_BATCH})")
        total = 0
        while True:  # por lotes: transacciones cortas que no bloquean las ingestas
            n = await self._run(lambda conn: conn.execute(sql, (before,)).rowcount)
            total += n
            if n < self.PRUNE_BATCH:
                break
        if table == "track_points":
            await self._run(lambda conn: conn.execute(
                "DELETE FROM tracks WHERE NOT EXISTS (SELECT 1 FROM track_points p"
                " WHERE p.object_type = tracks.object_type AND p.object_id = tracks.object_id)"))
        return total

    # ------------------------------------------------------------------ copia entre almacenes
    @staticmethod
    def _copy_where(table: str, after: tuple | None) -> tuple[str, list]:
        keys = copy_table(table)
        where, params = [], []
        if after:
            where.append(f"({', '.join(keys)}) > ({', '.join(['%s'] * len(keys))})")
            params.extend(after)
        if table == "kv":
            where.append("left(key, 7) <> 'schema_'")
        return (" WHERE " + " AND ".join(where)) if where else "", params

    async def export_rows(self, table: str, after: tuple | None = None, limit: int = 5000) -> list[dict]:
        keys = copy_table(table)
        where, params = self._copy_where(table, after)
        rows = await self._rows(f"SELECT * FROM {table}{where} ORDER BY {', '.join(keys)} LIMIT %s", (*params, limit))
        for r in rows:
            r.pop("geom", None)     # columna generada de PostGIS: la calcula cada almacén
        return rows

    async def import_rows(self, table: str, rows: list[dict]) -> int:
        keys = copy_table(table)
        if not rows:
            return 0

        def _import(conn):
            have = {r["column_name"] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema()"
                " AND table_name = %s", (table,))}
            cols = [c for c in rows[0] if c in have]
            update = [c for c in cols if c not in keys]
            sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
                   f" ON CONFLICT ({', '.join(keys)}) DO "
                   + ("UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in update) if update else "NOTHING"))
            json_cols = set(JSON_COLUMNS.get(table, ()))
            values = [[_json(r.get(c)) if c in json_cols else r.get(c) for c in cols] for r in rows]
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.executemany(sql, values)
                if table == "ingest_runs":   # la secuencia sigue tras el mayor id copiado
                    conn.execute("SELECT setval(pg_get_serial_sequence('ingest_runs', 'id'),"
                                 " greatest((SELECT max(id) FROM ingest_runs), 1))")
                stamps = [c for c in ("changed_at", "ingested_at") if c in cols]
                if stamps:   # las marcas nuevas deben quedar por encima de las copiadas (cursores de /sync)
                    top = ", ".join(f"(SELECT max({c}) FROM {table})" for c in stamps)
                    conn.execute(f"UPDATE dt_clock SET last = greatest(last, {top})")
            return len(values)
        return await self._run(_import)

    async def count_rows(self, table: str) -> int:
        where, params = self._copy_where(table, None)
        rows = await self._rows(f"SELECT count(*) AS n FROM {table}{where}", tuple(params))
        return rows[0]["n"]

    # ------------------------------------------------------------------ ejecuciones de ingesta
    async def start_run(self, source: str, product: str, trigger: str = "schedule") -> int:
        return await self._run(lambda conn: conn.execute(
            "INSERT INTO ingest_runs (source, product, trigger, started_at, status) VALUES (%s, %s, %s, %s, 'running')"
            " RETURNING id", (source, product, trigger, iso(utcnow()))).fetchone()["id"])

    async def finish_run(self, run_id: int, result: IngestResult, *, status: str = "success",
                         calls: int = 0, error: str | None = None) -> None:
        await self._run(lambda conn: conn.execute(
            "UPDATE ingest_runs SET finished_at=%s, status=%s, read_count=%s, accepted_count=%s, duplicate_count=%s,"
            " rejected_count=%s, calls_made=%s, error=%s WHERE id=%s",
            (iso(utcnow()), status, result.read, result.accepted, result.duplicates, result.rejected, calls,
             error[:500] if error else None, run_id)))

    async def recent_runs(self, *, source: str | None = None, limit: int = 100) -> list[dict]:
        sql = "SELECT * FROM ingest_runs" + (" WHERE source = %s" if source else "") + " ORDER BY id DESC LIMIT %s"
        return await self._rows(sql, [*([source] if source else []), limit])

    async def source_summary(self) -> list[dict]:
        return await self._rows("SELECT r.source, r.product, count(*) AS runs,"
                                " sum(CASE WHEN r.status='success' THEN 1 ELSE 0 END) AS ok,"
                                " sum(r.accepted_count) AS accepted, max(r.started_at) AS last_run,"
                                " (SELECT status FROM ingest_runs x WHERE x.source=r.source AND x.product=r.product"
                                "  ORDER BY id DESC LIMIT 1) AS last_status,"
                                " (SELECT error FROM ingest_runs x WHERE x.source=r.source AND x.product=r.product"
                                "  ORDER BY id DESC LIMIT 1) AS last_error,"
                                " max(CASE WHEN r.status IN ('success', 'partial') THEN r.finished_at END)"
                                "  AS last_success_at"
                                " FROM ingest_runs r GROUP BY r.source, r.product ORDER BY r.source, r.product")

    # ------------------------------------------------------------------ snapshots y kv
    async def put_snapshot(self, source: str, key: str, data: Any, ttl_s: int) -> None:
        now = utcnow()
        await self._run(lambda conn: conn.execute(
            "INSERT INTO snapshots VALUES (%s, %s, %s, %s, %s) ON CONFLICT (source, key) DO UPDATE"
            " SET data=excluded.data, fetched_at=excluded.fetched_at, expires_at=excluded.expires_at",
            (source, key, Jsonb(data), iso(now), iso(now + timedelta(seconds=ttl_s)))))

    async def get_snapshot(self, source: str, key: str, *, allow_expired: bool = False) -> dict | None:
        rows = await self._rows("SELECT * FROM snapshots WHERE source=%s AND key=%s", (source, key))
        if not rows:
            return None
        row = rows[0]
        row["expired"] = row["expires_at"] < iso(utcnow())
        if row["expired"] and not allow_expired:
            return None
        return row

    async def kv_get(self, key: str) -> Any:
        return await self._run(lambda conn: self._kv(conn, key))

    async def kv_set(self, key: str, value: Any) -> None:
        await self._run(lambda conn: self._kv_put(conn, key, value))

    # ------------------------------------------------------------------ cambios por cursor
    _CHANGES = {
        "events": ("events", "changed_at", ("source", "external_id"), None),
        "observations": ("observations", "ingested_at", ("source", "kind", "variable", "observed_at"), "site_key"),
        "series": ("series_points", "ingested_at", ("series_key", "region", "kind", "at"), "series_key"),
        "alerts": ("alerts", "changed_at", ("source", "external_id"), "source"),
    }

    async def changes(self, dataset: str, *, after: list | None = None, limit: int = 1000,
                      key: str | None = None) -> tuple[list[dict], list | None, bool]:
        """Mismo contrato que SQLiteStore.changes: filas en orden estable y cursor tras la última."""
        if dataset not in self._CHANGES:
            raise ValueError(f"dataset desconocido: {dataset}")
        table, ts, tie, key_col = self._CHANGES[dataset]
        order = (ts, *tie)
        where, params = [f"{ts} IS NOT NULL"], []
        if key is not None and key_col:
            where.append(f"{key_col} = %s")
            params.append(key)
        if after:
            if len(after) != len(order):
                raise ValueError("cursor incompatible con el dataset")
            where.append(f"({', '.join(order)}) > ({', '.join(['%s'] * len(order))})")
            params += list(after)
        select = self._EVENT_SELECT if dataset == "events" else "*"
        sql = f"SELECT {select} FROM {table} WHERE {' AND '.join(where)} ORDER BY {', '.join(order)} LIMIT %s"
        rows = await self._rows(sql, [*params, limit + 1])
        more = len(rows) > limit
        rows = rows[:limit]
        cursor = [rows[-1][c] for c in order] if rows else (list(after) if after else None)
        return rows, cursor, more

    # ------------------------------------------------------------------ copias (OPS, E7)
    def _pg_dump(self) -> str:
        names = ("pg_dump.exe", "pg_dump") if self.pg_bin else ()
        for name in names:
            if (self.pg_bin / name).is_file():
                return str(self.pg_bin / name)
        found = shutil.which("pg_dump")
        if not found:
            raise RuntimeError("pg_dump no encontrado: instálalo o indica su carpeta con DT_PG_BIN")
        return found

    async def backup(self, target: Path | str) -> dict:
        """Copia consistente en caliente con pg_dump en formato personalizado (restaurable con pg_restore)."""
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")

        def _dump():
            proc = subprocess.run([self._pg_dump(), "--format=custom", "--no-owner", "--file", str(tmp),
                                   "--dbname", self.dsn], capture_output=True, text=True, timeout=3600)
            if proc.returncode != 0:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"pg_dump falló: {proc.stderr.strip()[:300]}")
            tmp.replace(target)
            return {"path": str(target), "bytes": target.stat().st_size, "schema_version": self.schema_version}
        return await asyncio.to_thread(_dump)

    # ------------------------------------------------------------------ API keys
    @staticmethod
    def _key_row(row: dict) -> dict:
        row = dict(row)
        row.pop("token_hash", None)
        row["revoked"] = row["revoked_at"] is not None
        return row

    async def add_api_key(self, *, name: str, token_hash: str, scopes: list[str],
                          rate_per_min: int | None = None) -> dict:
        key_id = uuid.uuid4().hex[:12]

        def _ins(conn):
            row = conn.execute("INSERT INTO api_keys (id, name, token_hash, scopes, rate_per_min, created_at)"
                               " VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
                               (key_id, name, token_hash, Jsonb(sorted(set(scopes))), rate_per_min,
                                iso(utcnow()))).fetchone()
            return self._key_row(_render(row))
        return await self._run(_ins)

    async def list_api_keys(self) -> list[dict]:
        return [self._key_row(r) for r in await self._rows("SELECT * FROM api_keys ORDER BY created_at, id")]

    async def find_api_key(self, token_hash: str) -> dict | None:
        rows = await self._rows("SELECT * FROM api_keys WHERE token_hash = %s", (token_hash,))
        return self._key_row(rows[0]) if rows else None

    async def touch_api_key(self, key_id: str) -> None:
        await self._run(lambda conn: conn.execute("UPDATE api_keys SET last_used_at = %s WHERE id = %s",
                                                  (iso(utcnow()), key_id)))

    async def revoke_api_key(self, key_id: str) -> bool:
        return await self._run(lambda conn: conn.execute(
            "UPDATE api_keys SET revoked_at = %s WHERE id = %s AND revoked_at IS NULL",
            (iso(utcnow()), key_id)).rowcount > 0)

    async def stats(self) -> dict:
        def _s(conn):
            out = {}
            for t in ("locations", "observations", "forecasts", "forecast_issues", "events", "series_points",
                      "tracks", "track_points", "ingest_runs", "snapshots", "alerts"):
                out[t] = conn.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]
            out["bytes"] = conn.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"]
            return out
        return await self._run(_s)

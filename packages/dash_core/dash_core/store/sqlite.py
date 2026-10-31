"""Almacén de historial en SQLite (modo dev sin Docker y off-grid ligero).

Misma interfaz que el almacén TimescaleDB. Una conexión protegida por lock; las operaciones se
ejecutan en un hilo para no bloquear el bucle async. Todos los instantes se guardan como texto
ISO UTC con 'Z', que ordena correctamente como cadena.
"""

import asyncio
import hashlib
import json
import logging
import math
import sqlite3
import threading
import uuid
from collections.abc import Iterable
from datetime import timedelta
from pathlib import Path
from typing import Any

from ..timeutil import iso, parse_iso, utcnow
from . import sqlite_migrations
from .base import JSON_COLUMNS, PRIMARY_KEYS, PRUNABLE, copy_table
from .models import SEVERITIES, Alert, Event, Forecast, IngestResult, Observation, SeriesPoint, TrackPoint

log = logging.getLogger("dash_core.store")


_BUCKETS = {"hour": (13, ":00:00Z"), "day": (10, "T00:00:00Z"), "month": (7, "-01T00:00:00Z"),
            "year": (4, "-01-01T00:00:00Z")}
_STATS = {"avg": "AVG", "min": "MIN", "max": "MAX", "sum": "SUM", "count": "COUNT"}


def _bucket_sql(column: str, agg: str) -> str:
    n, suffix = _BUCKETS[agg]
    return f"substr({column}, 1, {n}) || '{suffix}'"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


class SQLiteStore:
    backend = "sqlite"

    def __init__(self, path: Path | str, *, track_retention_days: int = 30):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self.track_retention_days = track_retention_days
        self._last_stamp: str | None = None
        with self._lock:
            self._migrate()

    # ------------------------------------------------------------------ marcas de cambio
    def _stamp(self) -> str:
        """Instante UTC con microsegundos, estrictamente mayor que cualquier marca anterior (bajo el lock)."""
        if self._last_stamp is None:
            self._last_stamp = max((r[0] for r in self._conn.execute(
                "SELECT max(changed_at) FROM events UNION ALL SELECT max(ingested_at) FROM series_points"
                " UNION ALL SELECT max(ingested_at) FROM observations UNION ALL SELECT max(changed_at) FROM alerts")
                if r[0]), default="")
        now = utcnow()
        stamp = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        if stamp <= self._last_stamp:
            last = parse_iso(self._last_stamp)
            stamp = (last + timedelta(microseconds=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        self._last_stamp = stamp
        return stamp

    # ------------------------------------------------------------------ esquema
    def _migrate(self) -> None:
        conn = self._conn
        conn.executescript(sqlite_migrations.PRAGMAS)
        conn.execute(sqlite_migrations.KV_DDL)
        current = self.schema_version
        if current == 0 and conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observations'").fetchone():
            current = 1  # instalación anterior a las migraciones: ya tiene el esquema v1
            self._set_schema_version(1)
        latest = max(v for v, _ in sqlite_migrations.MIGRATIONS)
        if current > latest:
            raise RuntimeError(f"La base {self.path} está en el esquema v{current} y este código solo conoce "
                               f"hasta v{latest}: actualiza Otea")
        pending = [(v, sql) for v, sql in sqlite_migrations.MIGRATIONS if v > current]
        if pending and current > 0 and str(self.path) != ":memory:":
            self._backup_before_migration(current)
        for version, sql in pending:
            try:
                conn.executescript(f"BEGIN;\n{sql}\n;\nINSERT OR REPLACE INTO kv VALUES "
                                   f"('schema_version', '{version}', '{iso(utcnow())}');\nCOMMIT;")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            log.info("esquema SQLite migrado a v%s (%s)", version, self.path)

    def _set_schema_version(self, version: int) -> None:
        self._conn.execute("INSERT OR REPLACE INTO kv VALUES ('schema_version', ?, ?)", (json.dumps(version),
                                                                                         iso(utcnow())))

    @property
    def schema_version(self) -> int:
        """Versión del esquema aplicada (específica de SQLite; no forma parte de la interfaz Store)."""
        row = self._conn.execute("SELECT value FROM kv WHERE key = 'schema_version'").fetchone()
        return int(json.loads(row["value"])) if row else 0

    def _backup_before_migration(self, current: int) -> Path:
        stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
        target = self.path.with_name(f"{self.path.name}.bak-v{current}-{stamp}")
        dst = sqlite3.connect(str(target))
        try:
            self._conn.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")  # copia autocontenida en un solo fichero
        finally:
            dst.close()
        log.warning("copia de seguridad antes de migrar el esquema: %s", target)
        return target

    # ------------------------------------------------------------------ infraestructura
    async def _run(self, fn, *args):
        return await asyncio.to_thread(self._locked, fn, *args)

    def _locked(self, fn, *args):
        with self._lock:
            return fn(*args)

    def _write_many(self, sql: str, rows: list[tuple]) -> int:
        if not rows:
            return 0
        before = self._conn.total_changes
        self._conn.execute("BEGIN")
        try:
            self._conn.executemany(sql, rows)
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        return self._conn.total_changes - before

    def _query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    async def ping(self) -> dict:
        def _ping():
            (version,) = self._conn.execute("select sqlite_version()").fetchone()
            return {"ok": True, "backend": "sqlite", "version": version, "path": str(self.path)}
        return await self._run(_ping)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ ubicaciones
    async def add_location(self, *, name: str, lat: float, lon: float, country: str | None = None,
                           admin1: str | None = None, elevation_m: float | None = None,
                           timezone: str = "UTC", watch_radius_km: int = 300) -> dict:
        from .models import cell_key

        loc = {"id": uuid.uuid4().hex[:12], "name": name, "country": country, "admin1": admin1,
               "lat": round(lat, 5), "lon": round(lon, 5), "elevation_m": elevation_m, "timezone": timezone,
               "site_key": cell_key(lat, lon), "watch_radius_km": watch_radius_km, "created_at": iso(utcnow())}

        def _add():
            (n,) = self._conn.execute("SELECT count(*) FROM locations").fetchone()
            self._conn.execute(
                "INSERT INTO locations (id, name, country, admin1, lat, lon, elevation_m, timezone, site_key,"
                " watch_radius_km, sort_order, created_at) VALUES (:id, :name, :country, :admin1, :lat, :lon,"
                " :elevation_m, :timezone, :site_key, :watch_radius_km, :sort_order, :created_at)",
                {**loc, "sort_order": n})
        await self._run(_add)
        return await self.get_location(loc["id"])       # la fila completa, igual que get_location

    async def update_location(self, location_id: str, **fields: Any) -> None:
        allowed = {"name", "country", "admin1", "elevation_m", "timezone", "watch_radius_km", "sort_order"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        sql = "UPDATE locations SET " + ", ".join(f"{k} = :{k}" for k in sets) + " WHERE id = :id"
        await self._run(lambda: self._conn.execute(sql, {**sets, "id": location_id}))

    @staticmethod
    def _location_row(r: dict) -> dict:
        r["extra"] = json.loads(r["extra"] or "{}")       # objeto, como el jsonb de PostgreSQL
        return r

    async def list_locations(self) -> list[dict]:
        rows = await self._run(self._query, "SELECT * FROM locations ORDER BY sort_order, created_at")
        return [self._location_row(r) for r in rows]

    async def get_location(self, location_id: str) -> dict | None:
        rows = await self._run(self._query, "SELECT * FROM locations WHERE id = ?", (location_id,))
        return self._location_row(rows[0]) if rows else None

    async def delete_location(self, location_id: str) -> bool:
        def _del():
            return self._conn.execute("DELETE FROM locations WHERE id = ?", (location_id,)).rowcount > 0
        return await self._run(_del)

    # ------------------------------------------------------------------ observaciones
    async def upsert_observations(self, rows: list[Observation]) -> IngestResult:
        valid = [o for o in rows if o.value is not None]

        def _write():
            now = self._stamp()
            return self._write_many("INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    [(o.source, o.kind, o.site_key, o.variable, o.observed_at, o.value, o.quality,
                                      now) for o in valid])
        data = valid
        inserted = await self._run(_write)
        skipped_null = len(rows) - len(data)
        return IngestResult(read=len(rows), accepted=inserted, duplicates=len(data) - inserted,
                            rejected=skipped_null)

    async def latest_observations(self, site_key: str, *, kind: str | None = None) -> list[dict]:
        sql = ("SELECT o.* FROM observations o JOIN (SELECT variable, kind, max(observed_at) AS m FROM observations"
               " WHERE site_key = ? {k} GROUP BY variable, kind) l ON o.variable = l.variable AND o.kind = l.kind"
               " AND o.observed_at = l.m WHERE o.site_key = ? {k2}")
        params: list[Any] = [site_key]
        if kind:
            sql = sql.format(k="AND kind = ?", k2="AND o.kind = ?")
            params += [kind, site_key, kind]
        else:
            sql = sql.format(k="", k2="")
            params += [site_key]
        return await self._run(self._query, sql, params)

    async def series(self, site_key: str, variable: str, *, start: str | None = None, end: str | None = None,
                     agg: str = "raw", stat: str = "avg", kind: str | None = None,
                     source: str | None = None, limit: int = 200_000) -> list[dict]:
        where = ["site_key = ?", "variable = ?", "quality <> 'rejected'"]
        params: list[Any] = [site_key, variable]
        for cond, val in (("observed_at >= ?", start), ("observed_at <= ?", end), ("kind = ?", kind),
                          ("source = ?", source)):
            if val:
                where.append(cond)
                params.append(val)
        w = " AND ".join(where)
        if agg == "raw":
            sql = f"SELECT observed_at AS t, value AS v FROM observations WHERE {w} ORDER BY observed_at LIMIT ?"
        else:
            sql = (f"SELECT {_bucket_sql('observed_at', agg)} AS t, {_STATS[stat]}(value) AS v, count(*) AS n"
                   f" FROM observations WHERE {w} GROUP BY t ORDER BY t LIMIT ?")
        return await self._run(self._query, sql, [*params, limit])

    async def top_values(self, site_key: str, variable: str, *, descending: bool = True, limit: int = 5,
                         kind: str | None = None) -> list[dict]:
        sql = ("SELECT observed_at AS t, value AS v, kind, source FROM observations WHERE site_key=? AND variable=?"
               " AND quality <> 'rejected'" + (" AND kind=?" if kind else "")
               + f" ORDER BY value {'DESC' if descending else 'ASC'} LIMIT ?")
        return await self._run(self._query, sql, [site_key, variable, *([kind] if kind else []), limit])

    async def available_variables(self, site_key: str) -> list[dict]:
        return await self._run(self._query,
                               "SELECT variable, kind, source, count(*) AS n, min(observed_at) AS first,"
                               " max(observed_at) AS last FROM observations WHERE site_key = ?"
                               " GROUP BY variable, kind, source ORDER BY variable", (site_key,))

    # ------------------------------------------------------------------ previsiones
    async def upsert_forecast_issue(self, rows: list[Forecast]) -> IngestResult:
        """Guarda una emisión completa de (fuente, modelo, sitio, resolución) si cambió respecto a la última.

        Open-Meteo no indica la hora de la pasada del modelo; se usa la hora de obtención como
        issued_at y se evita duplicar emisiones idénticas comparando un resumen de los valores.
        """
        if not rows:
            return IngestResult()
        groups: dict[tuple, list[Forecast]] = {}
        for f in rows:
            groups.setdefault((f.source, f.model, f.site_key, f.resolution, f.issued_at), []).append(f)

        def _write():
            result = IngestResult()
            for (source, model, site, res, issued), items in groups.items():
                result.read += len(items)
                payload = sorted((f.variable, f.valid_at, f.value) for f in items)
                digest = hashlib.sha1(json.dumps(payload).encode()).hexdigest()
                last = self._conn.execute(
                    "SELECT digest FROM forecast_issues WHERE source=? AND model=? AND site_key=? AND resolution=?"
                    " ORDER BY issued_at DESC LIMIT 1", (source, model, site, res)).fetchone()
                if last and last["digest"] == digest:
                    result.duplicates += len(items)
                    continue
                self._conn.execute("BEGIN")
                try:
                    self._conn.executemany(
                        "INSERT OR REPLACE INTO forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(f.source, f.model, f.site_key, f.variable, f.resolution, f.issued_at, f.valid_at, f.value)
                         for f in items])
                    self._conn.execute("INSERT OR REPLACE INTO forecast_issues VALUES (?, ?, ?, ?, ?, ?, ?)",
                                       (source, model, site, res, issued, digest, len(items)))
                    self._conn.execute("COMMIT")
                except Exception:
                    self._conn.execute("ROLLBACK")
                    raise
                result.accepted += len(items)
            return result
        return await self._run(_write)

    async def latest_forecast(self, site_key: str, variables: list[str], *, resolution: str = "hourly",
                              models: list[str] | None = None, start: str | None = None,
                              end: str | None = None) -> dict[str, dict]:
        """{modelo: {issued_at, series: {variable: [[valid_at, valor], …]}}} con la última emisión de cada modelo."""
        def _q():
            sql = ("SELECT model, max(issued_at) AS issued FROM forecast_issues WHERE site_key=? AND resolution=?"
                   + (f" AND model IN ({','.join('?' * len(models))})" if models else "") + " GROUP BY model")
            issues = self._conn.execute(sql, [site_key, resolution, *(models or [])]).fetchall()
            out: dict[str, dict] = {}
            for row in issues:
                where = ["site_key=?", "model=?", "resolution=?", "issued_at=?",
                         f"variable IN ({','.join('?' * len(variables))})"]
                params: list[Any] = [site_key, row["model"], resolution, row["issued"], *variables]
                if start:
                    where.append("valid_at >= ?")
                    params.append(start)
                if end:
                    where.append("valid_at <= ?")
                    params.append(end)
                series: dict[str, list] = {v: [] for v in variables}
                for r in self._conn.execute(
                        f"SELECT variable, valid_at, value FROM forecasts WHERE {' AND '.join(where)}"
                        " ORDER BY valid_at", params):
                    series[r["variable"]].append([r["valid_at"], r["value"]])
                if any(series.values()):  # p. ej. el modelo de aire 'cams' no tiene temperatura
                    out[row["model"]] = {"issued_at": row["issued"], "series": series}
            return out
        return await self._run(_q)

    async def forecast_evolution(self, site_key: str, variable: str, valid_at: str, *,
                                 resolution: str = "hourly", models: list[str] | None = None) -> list[dict]:
        sql = ("SELECT model, issued_at, value FROM forecasts WHERE site_key=? AND variable=? AND valid_at=?"
               " AND resolution=?" + (f" AND model IN ({','.join('?' * len(models))})" if models else "")
               + " ORDER BY model, issued_at")
        return await self._run(self._query, sql, [site_key, variable, valid_at, resolution, *(models or [])])

    async def forecast_issues(self, site_key: str) -> list[dict]:
        return await self._run(self._query,
                               "SELECT model, resolution, count(*) AS issues, max(issued_at) AS last"
                               " FROM forecast_issues"
                               " WHERE site_key=? GROUP BY model, resolution ORDER BY model", (site_key,))

    # ------------------------------------------------------------------ eventos
    _EVENT_COLS = ("source", "external_id", "type", "origin", "title", "magnitude", "magnitude_unit", "depth_km",
                   "lat", "lon", "geometry", "started_at", "updated_at", "ended_at", "url", "properties")

    async def upsert_events(self, events: list[Event]) -> IngestResult:
        """Inserta o actualiza. changed_at solo cambia si cambia algún dato (sincronización por cursor)."""
        ingested = iso(utcnow())
        cols = self._EVENT_COLS
        data = {(e.source, e.external_id): (e.source, e.external_id, e.type, e.origin, e.title, e.magnitude,
                                            e.magnitude_unit, e.depth_km, e.lat, e.lon,
                                            json.dumps(e.geometry) if e.geometry else None, e.started_at,
                                            e.updated_at, e.ended_at, e.url,
                                            json.dumps(e.properties, ensure_ascii=False)) for e in events}

        def _write():
            now = self._stamp()
            existing: dict[tuple, tuple] = {}
            keys = list(data)
            for i in range(0, len(keys), 400):
                chunk = keys[i:i + 400]
                q = " OR ".join("(source=? AND external_id=?)" for _ in chunk)
                for r in self._conn.execute(f"SELECT {', '.join(cols)} FROM events WHERE {q}",
                                            [x for k in chunk for x in k]):
                    existing[(r[0], r[1])] = tuple(r)
            new = [row for key, row in data.items() if key not in existing]
            changed = [row for key, row in data.items() if key in existing and existing[key] != row]
            placeholders = ", ".join("?" * (len(cols) + 2))
            self._write_many(f"INSERT INTO events ({', '.join(cols)}, ingested_at, changed_at) VALUES ({placeholders})",
                             [(*row, ingested, now) for row in new])
            self._write_many(f"UPDATE events SET {', '.join(f'{c}=?' for c in cols[2:])}, changed_at=?"
                             " WHERE source=? AND external_id=?",
                             [(*row[2:], now, row[0], row[1]) for row in changed])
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
        where, params = ["1=1"], []
        if types:
            where.append(f"type IN ({','.join('?' * len(types))})")
            params += types
        if sources:
            where.append(f"source IN ({','.join('?' * len(sources))})")
            params += sources
        if start:
            where.append("started_at >= ?")
            params.append(start)
        if end:
            where.append("started_at <= ?")
            params.append(end)
        if min_magnitude is not None:
            where.append("magnitude >= ?")
            params.append(min_magnitude)
        if near:
            lat, lon, radius_km = near
            dlat = radius_km / 111.0
            dlon = radius_km / max(111.0 * math.cos(math.radians(lat)), 1e-6)
            bbox = (lon - dlon, lat - dlat, lon + dlon, lat + dlat)
        if bbox:
            w, s, e, n = bbox
            where.append("lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?")
            params += [s, n, w, e]
        sql = f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY started_at DESC LIMIT ?"
        rows = await self._run(self._query, sql, [*params, limit * (3 if near else 1)])
        for r in rows:
            r["properties"] = json.loads(r["properties"] or "{}")
            r["geometry"] = json.loads(r["geometry"]) if r["geometry"] else None
        if near:
            lat, lon, radius_km = near
            rows = [r for r in rows if r["lat"] is not None
                    and (r.setdefault("distance_km", round(haversine_km(lat, lon, r["lat"], r["lon"]), 1))
                         <= radius_km)][:limit]
        return rows

    async def events_timeline(self, *, bucket: str = "day", types: list[str] | None = None,
                              start: str | None = None, end: str | None = None,
                              bbox: tuple[float, float, float, float] | None = None) -> list[dict]:
        where, params = ["1=1"], []
        if types:
            where.append(f"type IN ({','.join('?' * len(types))})")
            params += types
        if start:
            where.append("started_at >= ?")
            params.append(start)
        if end:
            where.append("started_at <= ?")
            params.append(end)
        if bbox:
            w, s, e, n = bbox
            where.append("lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?")
            params += [s, n, w, e]
        sql = (f"SELECT {_bucket_sql('started_at', bucket)} AS t, type, count(*) AS n, max(magnitude) AS max_mag"
               f" FROM events WHERE {' AND '.join(where)} GROUP BY t, type ORDER BY t")
        return await self._run(self._query, sql, params)

    async def event_stats(self) -> list[dict]:
        return await self._run(self._query,
                               "SELECT source, type, count(*) AS n, min(started_at) AS first, max(started_at) AS last"
                               " FROM events GROUP BY source, type ORDER BY n DESC")

    # ------------------------------------------------------------------ avisos (C-CAP)
    _ALERT_COLS = ("source", "external_id", "event", "severity", "sent", "expires", "onset", "status", "msg_type",
                   "certainty", "urgency", "level", "hazard", "headline", "description", "instruction", "language",
                   "sender", "web", "areas", "geometry", "properties")

    async def upsert_alerts(self, alerts: list[Alert]) -> IngestResult:
        """Inserta o actualiza por (fuente, identificador CAP). changed_at solo cambia si cambia algún dato."""
        cols = self._ALERT_COLS
        data = {(a.source, a.external_id): (
            a.source, a.external_id, a.event, a.severity, a.sent, a.expires, a.onset, a.status, a.msg_type,
            a.certainty, a.urgency, a.level, a.hazard, a.headline, a.description, a.instruction, a.language,
            a.sender, a.web, json.dumps(a.areas, ensure_ascii=False),
            json.dumps(a.geometry) if a.geometry else None, json.dumps(a.properties, ensure_ascii=False))
            for a in alerts}
        ingested = iso(utcnow())

        def _write():
            now = self._stamp()
            existing: dict[tuple, tuple] = {}
            keys = list(data)
            for i in range(0, len(keys), 400):
                chunk = keys[i:i + 400]
                q = " OR ".join("(source=? AND external_id=?)" for _ in chunk)
                for r in self._conn.execute(f"SELECT {', '.join(cols)} FROM alerts WHERE {q}",
                                            [x for k in chunk for x in k]):
                    existing[(r[0], r[1])] = tuple(r)
            new = [row for key, row in data.items() if key not in existing]
            changed = [row for key, row in data.items() if key in existing and existing[key] != row]
            self._write_many(f"INSERT INTO alerts ({', '.join(cols)}, ingested_at, changed_at)"
                             f" VALUES ({', '.join('?' * (len(cols) + 2))})", [(*row, ingested, now) for row in new])
            self._write_many(f"UPDATE alerts SET {', '.join(f'{c}=?' for c in cols[2:])}, changed_at=?"
                             " WHERE source=? AND external_id=?", [(*row[2:], now, row[0], row[1]) for row in changed])
            changes = [{"kind": "alert", "op": op, "source": r[0], "external_id": r[1], "severity": r[3],
                        "level": r[11], "hazard": r[12]} for op, rows in (("created", new), ("updated", changed))
                       for r in rows]
            return IngestResult(read=len(alerts), accepted=len(new), duplicates=len(data) - len(new),
                                updated=len(changed), changes=changes)
        return await self._run(_write)

    @staticmethod
    def _alert_row(r: dict) -> dict:
        r["areas"] = json.loads(r["areas"] or "[]")
        r["geometry"] = json.loads(r["geometry"]) if r["geometry"] else None
        r["properties"] = json.loads(r["properties"] or "{}")
        return r

    async def query_alerts(self, *, active_at: str | None = None, sources: list[str] | None = None,
                           min_severity: str | None = None, hazards: list[str] | None = None,
                           geocode: str | None = None, include_inactive: bool = False,
                           limit: int = 1000) -> list[dict]:
        """Avisos vigentes en `active_at` (por defecto, ahora; incluye los que empiezan después), del más
        grave al menos grave y por inicio. `include_inactive` devuelve también caducados y sustituidos."""
        where, params = ["1=1"], []
        if not include_inactive:
            where += ["status = 'actual'", "expires > ?"]
            params.append(active_at or iso(utcnow()))
        if sources:
            where.append(f"source IN ({','.join('?' * len(sources))})")
            params += sources
        if hazards:
            where.append(f"hazard IN ({','.join('?' * len(hazards))})")
            params += hazards
        if min_severity:
            allowed = list(SEVERITIES[SEVERITIES.index(min_severity):])
            where.append(f"severity IN ({','.join('?' * len(allowed))})")
            params += allowed
        if geocode:
            where.append("areas LIKE ?")
            params.append(f'%"{geocode}"%')
        rank = "CASE severity " + " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(SEVERITIES)) + " END"
        sql = (f"SELECT * FROM alerts WHERE {' AND '.join(where)} ORDER BY {rank} DESC, coalesce(onset, sent),"
               " external_id LIMIT ?")
        rows = [self._alert_row(r) for r in await self._run(self._query, sql, [*params, limit])]
        if geocode:   # LIKE es un filtro previo: comprobar que es un geocódigo y no texto
            rows = [r for r in rows if any(geocode in (a.get("geocodes") or {}).values() for a in r["areas"])]
        return rows

    async def supersede_alerts(self, source: str, keep: list[str]) -> int:
        """Marca `superseded` los avisos vigentes de `source` que ya no están en su feed completo (`keep`)."""
        keep_set = set(keep)

        def _sup():
            now = self._stamp()
            ids = [r[0] for r in self._conn.execute(
                "SELECT external_id FROM alerts WHERE source=? AND status='actual' AND expires > ?",
                (source, iso(utcnow()))) if r[0] not in keep_set]
            return self._write_many("UPDATE alerts SET status='superseded', changed_at=? WHERE source=? AND"
                                    " external_id=?", [(now, source, i) for i in ids])
        return await self._run(_sup)

    # ------------------------------------------------------------------ series escalares
    async def upsert_series(self, points: list[SeriesPoint]) -> IngestResult:
        """Inserta o actualiza el valor; ingested_at solo cambia si el valor es nuevo o distinto."""
        def _write(sql: str):
            now = self._stamp()
            return self._write_many(sql, [(p.source, p.series_key, p.region, p.kind, p.at, p.value, p.unit, now)
                                          for p in points])
        data = points
        changed = await self._run(_write,
                                  "INSERT INTO series_points (source, series_key, region, kind, at, value, unit,"
                                  " ingested_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                                  " ON CONFLICT (series_key, region, kind, at) DO UPDATE SET value=excluded.value,"
                                  " unit=excluded.unit, source=excluded.source, ingested_at=excluded.ingested_at"
                                  " WHERE series_points.value IS NOT excluded.value"
                                  " OR series_points.unit IS NOT excluded.unit")
        by_key: dict[tuple[str, str], int] = {}
        for p in points:
            by_key[(p.series_key, p.region)] = by_key.get((p.series_key, p.region), 0) + 1
        changes = [{"kind": "series", "series_key": k, "region": r, "count": n} for (k, r), n in by_key.items()]
        return IngestResult(read=len(data), accepted=changed, duplicates=len(data) - changed,
                            changes=changes if changed else [])

    async def scalar_series(self, series_key: str, *, region: str | None = None, start: str | None = None,
                            end: str | None = None, agg: str = "raw", stat: str = "avg",
                            kind: str | None = None) -> list[dict]:
        where, params = ["series_key = ?"], [series_key]
        for cond, val in (("region = ?", region), ("at >= ?", start), ("at <= ?", end), ("kind = ?", kind)):
            if val:
                where.append(cond)
                params.append(val)
        w = " AND ".join(where)
        if agg == "raw":
            sql = f"SELECT at AS t, value AS v, region, kind, source FROM series_points WHERE {w} ORDER BY at"
        else:
            sql = (f"SELECT {_bucket_sql('at', agg)} AS t, {_STATS[stat]}(value) AS v, region, kind,"
                   f" max(source) AS source FROM series_points WHERE {w} GROUP BY t, region, kind ORDER BY t")
        return await self._run(self._query, sql, params)

    async def list_series(self) -> list[dict]:
        return await self._run(self._query,
                               "SELECT series_key, region, kind, source, unit, count(*) AS n, min(at) AS first,"
                               " max(at) AS last FROM series_points GROUP BY series_key, region, kind"
                               " ORDER BY series_key")

    # ------------------------------------------------------------------ seguimiento
    async def add_track_points(self, points: list[TrackPoint], labels: dict[tuple[str, str], dict] | None = None
                               ) -> IngestResult:
        now = iso(utcnow())
        data = [(p.object_type, p.object_id, p.at, p.lat, p.lon, p.alt_m, p.heading_deg, p.speed_ms, p.source)
                for p in points]

        def _write():
            n = self._write_many("INSERT OR IGNORE INTO track_points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", data)
            if labels:
                self._write_many(
                    "INSERT INTO tracks VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (object_type, object_id) DO UPDATE"
                    " SET label=coalesce(excluded.label, tracks.label), properties=excluded.properties,"
                    " last_seen=excluded.last_seen, last_source=excluded.last_source",
                    [(t, i, meta.get("label"), json.dumps(meta.get("properties", {}), ensure_ascii=False), now, now,
                      meta.get("source", "")) for (t, i), meta in labels.items()])
            return n
        inserted = await self._run(_write)
        types = sorted({p.object_type for p in points})
        changes = [{"kind": "track", "object_type": t, "count": sum(1 for p in points if p.object_type == t)}
                   for t in types] if inserted else []
        return IngestResult(read=len(data), accepted=inserted, duplicates=len(data) - inserted, changes=changes)

    async def trail(self, object_type: str, object_id: str, *, start: str | None = None,
                    limit: int = 5000) -> list[dict]:
        sql = ("SELECT at, lat, lon, alt_m, heading_deg, speed_ms, source FROM track_points WHERE object_type=?"
               " AND object_id=?" + (" AND at >= ?" if start else "") + " ORDER BY at LIMIT ?")
        params = [object_type, object_id, *([start] if start else []), limit]
        return await self._run(self._query, sql, params)

    async def get_track(self, object_type: str, object_id: str) -> dict | None:
        rows = await self._run(self._query, "SELECT * FROM tracks WHERE object_type=? AND object_id=?",
                               (object_type, object_id))
        if not rows:
            return None
        rows[0]["properties"] = json.loads(rows[0]["properties"] or "{}")
        return rows[0]

    async def prune_tracks(self) -> int:
        if self.track_retention_days <= 0:
            return 0
        return await self.prune("track_points", iso(utcnow() - timedelta(days=self.track_retention_days)))

    PRUNE_BATCH = 5000

    async def prune(self, table: str, before: str) -> int:
        if table not in PRUNABLE:
            raise ValueError(f"tabla sin retención: {table} (válidas: {', '.join(PRUNABLE)})")
        pk = PRIMARY_KEYS[table]
        sql = (f"DELETE FROM {table} WHERE ({', '.join(pk)}) IN "
               f"(SELECT {', '.join(pk)} FROM {table} WHERE {PRUNABLE[table]} < ? LIMIT {self.PRUNE_BATCH})")
        total = 0
        while True:  # por lotes: cada lote suelta el lock y no bloquea las ingestas
            n = await self._run(lambda: self._conn.execute(sql, (before,)).rowcount)
            total += n
            if n < self.PRUNE_BATCH:
                break
        if table == "track_points":
            await self._run(lambda: self._conn.execute(
                "DELETE FROM tracks WHERE NOT EXISTS (SELECT 1 FROM track_points p "
                "WHERE p.object_type = tracks.object_type AND p.object_id = tracks.object_id)"))
        return total

    # ------------------------------------------------------------------ copia entre almacenes
    def _copy_where(self, table: str, after: tuple | None) -> tuple[str, list]:
        keys = copy_table(table)
        where, params = [], []
        if after:
            where.append(f"({', '.join(keys)}) > ({', '.join('?' * len(keys))})")
            params.extend(after)
        if table == "kv":
            where.append("substr(key, 1, 7) <> 'schema_'")
        return (" WHERE " + " AND ".join(where)) if where else "", params

    async def export_rows(self, table: str, after: tuple | None = None, limit: int = 5000) -> list[dict]:
        keys = copy_table(table)
        where, params = self._copy_where(table, after)
        rows = await self._run(self._query, f"SELECT * FROM {table}{where} ORDER BY {', '.join(keys)} LIMIT ?",
                               (*params, limit))
        for r in rows:
            for col in JSON_COLUMNS.get(table, ()):
                if r.get(col) is not None:
                    r[col] = json.loads(r[col])
        return rows

    async def import_rows(self, table: str, rows: list[dict]) -> int:
        keys = copy_table(table)
        if not rows:
            return 0

        def _import():
            have = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})")}
            cols = [c for c in rows[0] if c in have]
            update = [c for c in cols if c not in keys]
            sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
                   f" ON CONFLICT ({', '.join(keys)}) DO "
                   + ("UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in update) if update else "NOTHING"))
            json_cols = set(JSON_COLUMNS.get(table, ()))
            values = [[json.dumps(r.get(c), ensure_ascii=False) if c in json_cols and r.get(c) is not None
                       else r.get(c) for c in cols] for r in rows]
            self._conn.execute("BEGIN")
            try:
                self._conn.executemany(sql, values)
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return len(values)
        return await self._run(_import)

    async def count_rows(self, table: str) -> int:
        where, params = self._copy_where(table, None)
        rows = await self._run(self._query, f"SELECT count(*) AS n FROM {table}{where}", tuple(params))
        return rows[0]["n"]

    # ------------------------------------------------------------------ ejecuciones de ingesta
    async def start_run(self, source: str, product: str, trigger: str = "schedule") -> int:
        def _ins():
            cur = self._conn.execute("INSERT INTO ingest_runs (source, product, trigger, started_at, status)"
                                     " VALUES (?, ?, ?, ?, 'running')", (source, product, trigger, iso(utcnow())))
            return cur.lastrowid
        return await self._run(_ins)

    async def finish_run(self, run_id: int, result: IngestResult, *, status: str = "success",
                         calls: int = 0, error: str | None = None) -> None:
        await self._run(lambda: self._conn.execute(
            "UPDATE ingest_runs SET finished_at=?, status=?, read_count=?, accepted_count=?, duplicate_count=?,"
            " rejected_count=?, calls_made=?, error=? WHERE id=?",
            (iso(utcnow()), status, result.read, result.accepted, result.duplicates, result.rejected, calls,
             error[:500] if error else None, run_id)))

    async def recent_runs(self, *, source: str | None = None, limit: int = 100) -> list[dict]:
        sql = "SELECT * FROM ingest_runs" + (" WHERE source = ?" if source else "") + " ORDER BY id DESC LIMIT ?"
        return await self._run(self._query, sql, [*([source] if source else []), limit])

    async def source_summary(self) -> list[dict]:
        return await self._run(self._query,
                               "SELECT r.source, r.product, count(*) AS runs,"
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
        from datetime import timedelta
        now = utcnow()
        await self._run(lambda: self._conn.execute(
            "INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?, ?, ?)",
            (source, key, json.dumps(data, ensure_ascii=False), iso(now), iso(now + timedelta(seconds=ttl_s)))))

    async def get_snapshot(self, source: str, key: str, *, allow_expired: bool = False) -> dict | None:
        rows = await self._run(self._query, "SELECT * FROM snapshots WHERE source=? AND key=?", (source, key))
        if not rows:
            return None
        row = rows[0]
        row["expired"] = row["expires_at"] < iso(utcnow())
        if row["expired"] and not allow_expired:
            return None
        row["data"] = json.loads(row["data"])
        return row

    async def kv_get(self, key: str) -> Any:
        rows = await self._run(self._query, "SELECT value FROM kv WHERE key = ?", (key,))
        return json.loads(rows[0]["value"]) if rows else None

    async def kv_set(self, key: str, value: Any) -> None:
        await self._run(lambda: self._conn.execute("INSERT OR REPLACE INTO kv VALUES (?, ?, ?)",
                                                   (key, json.dumps(value), iso(utcnow()))))

    # ------------------------------------------------------------------ cambios por cursor
    _CHANGES = {
        # dataset: (tabla, columna de cambio, columnas de desempate, filtro opcional)
        "events": ("events", "changed_at", ("source", "external_id"), None),
        "observations": ("observations", "ingested_at", ("source", "kind", "variable", "observed_at"), "site_key"),
        "series": ("series_points", "ingested_at", ("series_key", "region", "kind", "at"), "series_key"),
        "alerts": ("alerts", "changed_at", ("source", "external_id"), "source"),
    }

    async def changes(self, dataset: str, *, after: list | None = None, limit: int = 1000,
                      key: str | None = None) -> tuple[list[dict], list | None, bool]:
        """Filas nuevas o cambiadas en orden estable; `after` es el cursor devuelto por la llamada anterior.

        key filtra por site_key (observations) o series_key (series). Devuelve (filas, cursor, quedan_más):
        el cursor apunta tras la última fila devuelta (o es `after` si no hay nada nuevo) y sirve para
        reanudar más tarde sin perder ni repetir filas.
        """
        if dataset not in self._CHANGES:
            raise ValueError(f"dataset desconocido: {dataset}")
        table, ts, tie, key_col = self._CHANGES[dataset]
        order = (ts, *tie)
        where, params = [f"{ts} IS NOT NULL"], []
        if key is not None and key_col:
            where.append(f"{key_col} = ?")
            params.append(key)
        if after:
            if len(after) != len(order):
                raise ValueError("cursor incompatible con el dataset")
            where.append(f"({', '.join(order)}) > ({', '.join('?' * len(order))})")
            params += list(after)
        sql = (f"SELECT * FROM {table} WHERE {' AND '.join(where)} ORDER BY {', '.join(order)} LIMIT ?")
        rows = await self._run(self._query, sql, [*params, limit + 1])
        more = len(rows) > limit
        rows = rows[:limit]
        for r in rows:
            if dataset == "events":
                r["properties"] = json.loads(r["properties"] or "{}")
                r["geometry"] = json.loads(r["geometry"]) if r["geometry"] else None
            elif dataset == "alerts":
                self._alert_row(r)
        cursor = [rows[-1][c] for c in order] if rows else (list(after) if after else None)
        return rows, cursor, more

    # ------------------------------------------------------------------ copias (OPS, E7)
    async def backup(self, target: Path | str) -> dict:
        """Copia consistente en caliente (API de backup de SQLite) a un único fichero autocontenido."""
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")

        def _copy():
            dst = sqlite3.connect(str(tmp))
            try:
                self._conn.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")
                ok = dst.execute("PRAGMA quick_check").fetchone()[0]
            finally:
                dst.close()
            if ok != "ok":
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"la copia no pasa quick_check: {ok}")
            tmp.replace(target)
            return {"path": str(target), "bytes": target.stat().st_size, "schema_version": self.schema_version}
        return await self._run(_copy)

    # ------------------------------------------------------------------ API keys
    @staticmethod
    def _key_row(row: dict) -> dict:
        row = dict(row)
        row.pop("token_hash", None)
        row["scopes"] = json.loads(row["scopes"])
        row["revoked"] = row["revoked_at"] is not None
        return row

    async def add_api_key(self, *, name: str, token_hash: str, scopes: list[str],
                          rate_per_min: int | None = None) -> dict:
        key_id = uuid.uuid4().hex[:12]
        now = iso(utcnow())

        def _ins():
            self._conn.execute("INSERT INTO api_keys (id, name, token_hash, scopes, rate_per_min, created_at)"
                               " VALUES (?, ?, ?, ?, ?, ?)",
                               (key_id, name, token_hash, json.dumps(sorted(set(scopes))), rate_per_min, now))
            return self._key_row(self._query("SELECT * FROM api_keys WHERE id = ?", (key_id,))[0])
        return await self._run(_ins)

    async def list_api_keys(self) -> list[dict]:
        rows = await self._run(self._query, "SELECT * FROM api_keys ORDER BY created_at, id")
        return [self._key_row(r) for r in rows]

    async def find_api_key(self, token_hash: str) -> dict | None:
        rows = await self._run(self._query, "SELECT * FROM api_keys WHERE token_hash = ?", (token_hash,))
        return self._key_row(rows[0]) if rows else None

    async def touch_api_key(self, key_id: str) -> None:
        await self._run(lambda: self._conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?",
                                                   (iso(utcnow()), key_id)))

    async def revoke_api_key(self, key_id: str) -> bool:
        def _rev():
            cur = self._conn.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                                     (iso(utcnow()), key_id))
            return cur.rowcount > 0
        return await self._run(_rev)

    async def stats(self) -> dict:
        def _s():
            out = {}
            for t in ("locations", "observations", "forecasts", "forecast_issues", "events", "series_points",
                      "tracks", "track_points", "ingest_runs", "snapshots", "alerts"):
                (out[t],) = self._conn.execute(f"SELECT count(*) FROM {t}").fetchone()
            files = [self.path, *(self.path.with_name(self.path.name + s) for s in ("-wal", "-shm"))]
            out["bytes"] = sum(f.stat().st_size for f in files if f.exists())
            return out
        return await self._run(_s)

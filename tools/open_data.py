"""Datos abiertos de la edición Pages: exportar la base a CSV.gz pequeños y reconstruirla desde ellos.

Uso:
  python tools/open_data.py export --db data/dash.sqlite3 --out <rama data> [--full]
  python tools/open_data.py export-forecasts --db data/dash.sqlite3 --out <dir> --day 2026-10-21
  python tools/open_data.py import --src <rama data> --db data/dash.sqlite3

Lee la SQLite de la edición Pages directamente (solo lectura): así la exportación es incremental (solo los
ficheros con filas nuevas, por `ingested_at`/`changed_at`) y la memoria está acotada (una partición cada vez).
Ficheros (ver infrastructure/pages/pages.yaml → open_data):
- datos/<tabla>/historico/<comunidad>/<ciudad>/<AAAA>.csv.gz   antes de `daily_files_from` (por ciudad y año)
- datos/<tabla>/diario/<AAAA>/<MM>/<AAAA-MM-DD>.csv.gz          desde `daily_files_from` (un día, todas)
- datos/<tabla>/<tabla>.csv.gz                                  tablas pequeñas sin fecha (lugares, estado)
Las filas van ordenadas por la clave primaria y el gzip sin fecha: lo que no cambia da los mismos bytes y
git no guarda nada nuevo. Un fichero de más de `max_file_mb` se parte en «-parte-N».
"""

import argparse
import contextlib
import csv
import gzip
import io
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from pages_common import load_cities, load_config  # noqa: E402

# tabla: (expresión SQL de la fecha o None, agrupar por ciudad, columna que marca cambios o None)
TABLES: dict[str, tuple[str | None, bool, str | None]] = {
    "locations": (None, False, None),
    "observations": ("observed_at", True, "ingested_at"),
    "events": ("COALESCE(started_at, updated_at, ingested_at)", False, "changed_at"),
    "series_points": ("at", False, "ingested_at"),
    "tracks": (None, False, None),
    "track_points": ("at", False, "at"),
    "snapshots": (None, False, None),
    "alerts": ("COALESCE(sent, onset, ingested_at)", False, "changed_at"),
    "forecasts": ("issued_at", True, None),
    "forecast_issues": ("issued_at", True, None),
}
STATE = "datos/_estado/export.json"
csv.field_size_limit(2**31 - 1)      # instantáneas grandes (catálogos, geometrías) en un solo campo
LICENSES = "LICENCIAS.md"


def _pk(table: str) -> tuple[str, ...]:
    from dash_core.store.base import COPY_TABLES
    return COPY_TABLES[table]


def _connect(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


class Exporter:
    def __init__(self, db: Path, out: Path, config: dict | None = None, cities: dict | None = None):
        self.db, self.out = db, out
        cfg = config or load_config()
        self.od = cfg["open_data"]
        priv = cfg.get("privacy", {})
        self.excluded_sites = set(priv.get("exclude_sites", []))
        self.excluded_ids = set(priv.get("exclude_location_ids", []))
        self.daily_from = self.od["daily_files_from"]
        self.max_bytes = int(self.od["max_file_mb"] * 1024 * 1024)
        c = cities or load_cities()
        self.city_path = {}
        from dash_core.store.models import cell_key
        for city in c["cities"]:
            self.city_path[cell_key(city["lat"], city["lon"])] = f"{city['community']}/{city['slug']}"
        self.written: list[str] = []
        self.fields: dict[str, list[str]] = {}

    # ---------------------------------------------------------------- privacidad
    def _private(self, row: sqlite3.Row) -> bool:
        for v in tuple(row):
            if isinstance(v, str) and (v in self.excluded_sites or v in self.excluded_ids
                                       or any(s in v for s in self.excluded_sites | self.excluded_ids)):
                return True
        return False

    # ---------------------------------------------------------------- particiones
    def _site_dir(self, site: str | None) -> str:
        if not site:
            return "global"
        return self.city_path.get(site) or "otros/" + "".join(ch if ch.isalnum() else "_" for ch in site)

    def partition(self, table: str, day: str | None, site: str | None) -> str:
        if TABLES[table][0] is None:
            return f"datos/{table}/{table}"
        day = (day or "0000-01-01")[:10]
        if day >= self.daily_from:
            return f"datos/{table}/diario/{day[:4]}/{day[5:7]}/{day}"
        return f"datos/{table}/historico/{self._site_dir(site) if TABLES[table][1] else 'global'}/{day[:4]}"

    # ---------------------------------------------------------------- escritura
    @staticmethod
    def _csv(columns: list[str], rows: list[tuple]) -> bytes:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(columns)
        for r in rows:
            w.writerow(["" if v is None else repr(v) if isinstance(v, float) else v for v in r])
        return buf.getvalue().encode("utf-8")

    def _write(self, rel: str, columns: list[str], rows: list[tuple]) -> None:
        data = gzip.compress(self._csv(columns, rows), mtime=0)
        parts = [(rel, data)]
        if len(data) > self.max_bytes and len(rows) > 1:          # se parte por filas en trozos que quepan
            n = -(-len(data) // self.max_bytes) + 1
            size = -(-len(rows) // n)
            parts = [(f"{rel}-parte-{i + 1}", gzip.compress(self._csv(columns, rows[i * size:(i + 1) * size]), mtime=0))
                     for i in range(n)]
        for name, blob in parts:
            path = self.out / f"{name}.csv.gz"
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() or path.read_bytes() != blob:
                path.write_bytes(blob)
                self.written.append(path.relative_to(self.out).as_posix())

    # ---------------------------------------------------------------- tablas
    def _dirty_parts(self, con: sqlite3.Connection, table: str, since: str | None) -> tuple[set[str], str] | None:
        """Particiones con filas nuevas desde `since` y el primer día afectado. None: exportarlo todo."""
        time_expr, by_site, mark = TABLES[table]
        if since is None or time_expr is None or mark is None:
            return None
        site = "site_key" if by_site else "NULL"
        rows = con.execute(f"SELECT DISTINCT substr({time_expr}, 1, 10), {site} FROM {table} WHERE {mark} > ?",
                           (since,)).fetchall()
        parts = {self.partition(table, d, s) for d, s in rows}
        return parts, min((d or "0000-01-01" for d, _ in rows), default="9999-12-31")

    def export_table(self, con: sqlite3.Connection, table: str, since: str | None = None) -> int:
        """Escribe las particiones de la tabla (todas, o solo las que han cambiado). Devuelve filas leídas."""
        time_expr, by_site, _ = TABLES[table]
        dirty = self._dirty_parts(con, table, since)
        if dirty is not None and not dirty[0]:
            return 0
        pk = ", ".join(_pk(table))
        if time_expr is None:
            queries = [(f"SELECT *, NULL AS _day, NULL AS _site FROM {table} ORDER BY {pk}", ())]
        else:
            site = "site_key" if by_site else "NULL"
            first = dirty[1][:4] + "-01-01" if dirty else "0000-01-01"     # las anuales, enteras
            sel = f"SELECT *, substr({time_expr}, 1, 10) AS _day, {site} AS _site FROM {table}"
            # Dos pasadas, para que cada partición salga seguida: histórico por ciudad y año, y lo diario por día
            queries = [(f"{sel} WHERE substr({time_expr}, 1, 10) >= ? AND substr({time_expr}, 1, 10) < ?"
                        f" ORDER BY _site, _day", (first, self.daily_from)),
                       (f"{sel} WHERE substr({time_expr}, 1, 10) >= ? ORDER BY _day",
                        (max(dirty[1] if dirty else "0000-01-01", self.daily_from),))]
        n = 0
        for sql, args in queries:
            current, buf, columns = None, [], None
            for row in con.execute(sql, args):
                if columns is None:
                    columns = [k for k in row.keys() if k not in ("_day", "_site")]
                    self.fields[table] = columns
                n += 1
                part = self.partition(table, row["_day"], row["_site"])
                if part != current:
                    self._maybe_flush(table, current, columns, buf, dirty)
                    current, buf = part, []
                if not self._private(row):
                    buf.append(tuple(row)[:len(columns)])
            self._maybe_flush(table, current, columns, buf, dirty)
        return n

    def _maybe_flush(self, table: str, part: str | None, columns: list[str] | None, rows: list[tuple],
                     dirty: tuple[set[str], str] | None) -> None:
        if part is None or not rows or (dirty is not None and part not in dirty[0]):
            return      # sin filas (p. ej. todas privadas) no hay fichero: ni siquiera su nombre debe salir
        pk = [columns.index(k) for k in _pk(table)]
        rows.sort(key=lambda t: tuple("" if t[i] is None else str(t[i]) for i in pk))
        self._write(part, columns, rows)

    def export_kv(self, con: sqlite3.Connection) -> None:
        prefixes = tuple(self.od.get("kv_prefixes", []))
        rows = [tuple(r) for r in con.execute("SELECT key, value FROM kv ORDER BY key")
                if r["key"].startswith(prefixes) and not self._private(r)]
        self._write("datos/_estado/kv", ["key", "value"], rows)

    def run(self, full: bool = False) -> list[str]:
        state_path = self.out / STATE
        state = {} if full or not state_path.exists() else json.loads(state_path.read_text(encoding="utf-8"))
        with contextlib.closing(_connect(self.db)) as con:
            started = con.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ', 'now')").fetchone()[0]
            counts = {}
            for table in self.od["git_tables"]:
                counts[table] = self.export_table(con, table, state.get("since"))
            self.export_kv(con)
            self._datapackage(con)
        self._texts()
        state_path.parent.mkdir(parents=True, exist_ok=True)
        # Margen de 1 h: filas que se escribían mientras se exportaba
        since = started[:11] + f"{max(0, int(started[11:13]) - 1):02d}" + started[13:]
        state_path.write_text(json.dumps({"since": since, "rows": counts}, indent=1, sort_keys=True) + "\n",
                              encoding="utf-8", newline="\n")
        return self.written

    # ---------------------------------------------------------------- descripción
    def _put_text(self, rel: str, text: str) -> None:
        path = self.out / rel
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8", newline="\n")
            self.written.append(rel)

    def _texts(self) -> None:
        """README.md (cómo están los ficheros) y LICENCIAS.md (atribución de cada fuente, de su plugin.yaml)."""
        import yaml
        rows = []
        for manifest in sorted((Path(__file__).resolve().parents[1] / "plugins").glob("*/plugin.yaml")):
            m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
            if m.get("attribution") or m.get("license_policies"):
                rows.append(f"| `{m['id']}` | {m.get('name', '')} | {', '.join(m.get('license_policies') or []) or '—'} "
                            f"| {(m.get('attribution') or '—').strip()} |")
        self._put_text(LICENSES, "# Licencias y atribución de las fuentes\n\n"
                       "Cada dato conserva la licencia de su fuente (columna `source` de cada tabla). Al reutilizarlos, "
                       "cita la fuente como indica su atribución y, si quieres, a Otea.\n\n"
                       "| Fuente | Nombre | Licencia | Atribución |\n|---|---|---|---|\n" + "\n".join(rows) + "\n")
        self._put_text("README.md", f"""# Otea — datos abiertos

Datos que recoge la edición web de **Otea — Tu observatorio del entorno** (capitales de provincia de España):
tiempo de varios modelos, observaciones, avisos, terremotos, incendios, ríos, embalses y más.
Se actualiza cada día con GitHub Actions. Esquema de cada tabla en `datapackage.json` (Frictionless Data).

- `datos/<tabla>/historico/<comunidad>/<ciudad>/<AAAA>.csv.gz`: antes del {self.daily_from}, por ciudad y año.
- `datos/<tabla>/diario/<AAAA>/<MM>/<AAAA-MM-DD>.csv.gz`: desde el {self.daily_from}, un fichero por día.
- `datos/<tabla>/<tabla>.csv.gz`: tablas sin fecha (lugares, trayectorias, instantáneas).
- Las predicciones (`forecasts`, `forecast_issues`) van en las Releases «predicciones-AAAA-MM» del repositorio,
  y la base SQLite completa en la Release «base».

Instantes en UTC (ISO 8601 con `Z`), unidades del Sistema Internacional, celda vacía si el dato no se conoce.
Licencias y atribución de cada fuente: [LICENCIAS.md](LICENCIAS.md).
""")

    def _datapackage(self, con: sqlite3.Connection) -> None:
        from dash_core.store.base import JSON_COLUMNS
        resources = []
        for table in [*self.od["git_tables"], *self.od.get("release_tables", [])]:
            cols = con.execute(f"PRAGMA table_info({table})").fetchall()
            fields = [{"name": c["name"],
                       "type": "object" if c["name"] in JSON_COLUMNS.get(table, ()) else
                       {"REAL": "number", "INTEGER": "integer"}.get(c["type"], "string")} for c in cols]
            where = "Releases «predicciones-AAAA-MM»" if table in self.od.get("release_tables", []) else \
                f"datos/{table}/"
            resources.append({"name": table, "path": where, "format": "csv", "compression": "gz",
                              "schema": {"fields": fields, "primaryKey": list(_pk(table))}})
        pkg = {"name": "otea-datos", "title": "Otea — datos abiertos",
               "description": "Tiempo, avisos, riesgos y entorno de las capitales de provincia de España, "
                              "recogidos por la edición Pages de Otea. Instantes en UTC (ISO 8601 con Z), unidades SI.",
               "licenses": [{"name": "CC-BY-4.0", "title": "Cada fuente conserva su licencia: ver LICENCIAS.md"}],
               "resources": resources}
        path = self.out / "datapackage.json"
        text = json.dumps(pkg, ensure_ascii=False, indent=1) + "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8", newline="\n")
            self.written.append("datapackage.json")


def export_forecasts(db: Path, out: Path, day: date, config: dict | None = None) -> list[Path]:
    """Predicciones emitidas ese día (UTC): para un asset de la Release del mes. Sin las filas privadas."""
    ex = Exporter(db, out, config)
    files = []
    with contextlib.closing(_connect(db)) as con:
        for table, name in (("forecasts", "predicciones"), ("forecast_issues", "emisiones")):
            rows = [r for r in con.execute(f"SELECT * FROM {table} WHERE substr(issued_at, 1, 10) = ?",
                                           (day.isoformat(),)) if not ex._private(r)]
            if not rows:
                continue
            columns = list(rows[0].keys())
            pk = [columns.index(k) for k in _pk(table)]
            tuples = sorted((tuple(r) for r in rows), key=lambda t: tuple(str(t[i]) for i in pk))
            path = out / f"{name}-{day.isoformat()}.csv.gz"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.compress(Exporter._csv(columns, tuples), mtime=0))
            files.append(path)
    return files


# ---------------------------------------------------------------- reconstrucción
def _typed(value: str, ftype: str):
    if value == "":
        return None
    if ftype == "integer":
        return int(value)
    if ftype == "number":
        return float(value)
    if ftype == "object":
        return json.loads(value)
    return value


async def import_dir(src: Path, store) -> dict[str, int]:
    """Carga en `store` todos los CSV.gz de la rama data (upsert: se puede repetir). Devuelve filas por tabla."""
    pkg = json.loads((src / "datapackage.json").read_text(encoding="utf-8"))
    types = {r["name"]: {f["name"]: f["type"] for f in r["schema"]["fields"]} for r in pkg["resources"]}
    counts: dict[str, int] = {}
    for table in TABLES:
        base = src / "datos" / table
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.csv.gz")):
            with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
                rows = [{k: _typed(v, types[table].get(k, "string")) for k, v in r.items()} for r in csv.DictReader(f)]
            for i in range(0, len(rows), 5000):
                counts[table] = counts.get(table, 0) + await store.import_rows(table, rows[i:i + 5000])
    kv = src / "datos" / "_estado" / "kv.csv.gz"
    if kv.exists():
        with gzip.open(kv, "rt", encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                await store.kv_set(r["key"], json.loads(r["value"]))
    return counts


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # consola de Windows (cp1252)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--db", type=Path, required=True)
    e.add_argument("--out", type=Path, required=True)
    e.add_argument("--full", action="store_true", help="todo, no solo lo que ha cambiado")
    f = sub.add_parser("export-forecasts")
    f.add_argument("--db", type=Path, required=True)
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--day", type=date.fromisoformat, required=True)
    i = sub.add_parser("import")
    i.add_argument("--src", type=Path, required=True)
    i.add_argument("--db", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.cmd == "export":
        written = Exporter(args.db, args.out).run(full=args.full)
        print(f"{len(written)} ficheros nuevos o cambiados")
    elif args.cmd == "export-forecasts":
        for p in export_forecasts(args.db, args.out, args.day):
            print(p)
    else:
        import asyncio

        from dash_core.store.sqlite import SQLiteStore
        store = SQLiteStore(args.db)
        try:
            print(json.dumps(asyncio.run(import_dir(args.src, store)), indent=1))
        finally:
            store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

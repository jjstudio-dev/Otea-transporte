"""Copia del historial entre almacenes (`dash-tiempo db copy`), p. ej. de SQLite a PostgreSQL.

Recorre cada tabla por su clave en lotes (`export_rows`) y los escribe con upsert (`import_rows`): se puede
repetir o reanudar sin duplicar nada. Al final compara los recuentos de origen y destino.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from .base import COPY_TABLES, Store

Progress = Callable[[str, int, int], None]      # (tabla, copiadas, total)


@dataclass
class CopyReport:
    tables: dict[str, dict[str, int]] = field(default_factory=dict)   # {tabla: {source, copied, target}}

    @property
    def ok(self) -> bool:
        """El destino tiene al menos las filas del origen (puede tener más si ya traía datos)."""
        return all(t["target"] >= t["source"] for t in self.tables.values())

    @property
    def mismatches(self) -> list[str]:
        return [name for name, t in self.tables.items() if t["target"] < t["source"]]


async def copy_store(source: Store, target: Store, *, tables: list[str] | None = None, batch: int = 5000,
                     dry_run: bool = False, progress: Progress | None = None) -> CopyReport:
    names = tables or list(COPY_TABLES)
    unknown = [t for t in names if t not in COPY_TABLES]
    if unknown:
        raise ValueError(f"tablas desconocidas: {', '.join(unknown)} (válidas: {', '.join(COPY_TABLES)})")
    report = CopyReport()
    for table in [t for t in COPY_TABLES if t in names]:     # el orden de COPY_TABLES, no el pedido
        total = await source.count_rows(table)
        copied, after = 0, None
        while not dry_run:
            rows = await source.export_rows(table, after=after, limit=batch)
            if not rows:
                break
            copied += await target.import_rows(table, rows)
            after = tuple(rows[-1][k] for k in COPY_TABLES[table])
            if progress:
                progress(table, copied, total)
            if len(rows) < batch:
                break
        report.tables[table] = {"source": total, "copied": copied,
                                "target": await target.count_rows(table)}
    return report

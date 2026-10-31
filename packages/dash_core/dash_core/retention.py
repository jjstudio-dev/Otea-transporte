"""Retención por tabla (E7b).

Por defecto se guarda **todo**. Las reglas van en `retention.yaml`, que se busca en este orden:
`DT_RETENTION_FILE`, `<config_dir>/retention.yaml` y `<data_dir>/retention.yaml`. Ejemplo comentado en
`infrastructure/retention.example.yaml`:

    tables:
      track_points:  { keep_days: 30 }                         # se purga lo anterior a 30 días
      forecasts:     { keep_days: null, sacrificable_days: 365 }  # null = siempre; al 90 % de disco, 1 año
    tiles: { max_gb: 5 }
    disk:  { warn_used: 0.75, act_used: 0.90 }

`keep_days` se aplica cada noche (tarea `core.retention`). `sacrificable_days` solo cuando el disco pasa
de `act_used` (tarea `core.disk_watch`). Las tablas válidas son las de `dash_core.store.base.PRUNABLE`.
"""

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from . import paths
from .store.base import PRUNABLE
from .timeutil import iso, utcnow

FILENAME = "retention.yaml"


@dataclass(frozen=True)
class Rule:
    keep_days: int | None = None          # None = indefinido
    sacrificable_days: int | None = None  # se aplica solo con el disco por encima de act_used


@dataclass
class RetentionConfig:
    tables: dict[str, Rule] = field(default_factory=dict)
    tiles_max_gb: float | None = 5.0
    disk_warn_used: float = 0.75
    disk_act_used: float = 0.90
    source: str = "valores por defecto"

    def as_dict(self) -> dict:
        return {"source": self.source,
                "tables": {t: {"keep_days": r.keep_days, "sacrificable_days": r.sacrificable_days}
                           for t, r in sorted(self.tables.items())},
                "tiles": {"max_gb": self.tiles_max_gb},
                "disk": {"warn_used": self.disk_warn_used, "act_used": self.disk_act_used}}


def defaults(settings) -> RetentionConfig:
    track_days = settings.sqlite_track_retention_days or None
    return RetentionConfig(tables={
        "track_points": Rule(keep_days=track_days),          # niveles 2-3: 30 días
        "ingest_runs": Rule(keep_days=90),                   # registro de ejecuciones, no datos
        "snapshots": Rule(keep_days=30),                     # instantáneas caducadas hace más de 30 días
        "forecasts": Rule(sacrificable_days=365),            # emisiones viejas: lo primero si falta disco
        "forecast_issues": Rule(sacrificable_days=365),
    })


def _days(value, where: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{where}: debe ser un entero >= 1 o null")
    return value


def _ratio(value, where: str) -> float:
    if not isinstance(value, (int, float)) or not 0 < value < 1:
        raise ValueError(f"{where}: debe ser una fracción entre 0 y 1")
    return float(value)


def parse(raw: dict, base: RetentionConfig, source: str) -> RetentionConfig:
    """Mezcla el YAML sobre `base`: una tabla del fichero sustituye a su regla por defecto."""
    raw = raw or {}
    unknown = set(raw) - {"tables", "tiles", "disk"}
    if unknown:
        raise ValueError(f"{source}: claves desconocidas {sorted(unknown)}")
    tables = dict(base.tables)
    for table, rule in (raw.get("tables") or {}).items():
        if table not in PRUNABLE:
            raise ValueError(f"{source}: tabla sin retención {table!r} (válidas: {', '.join(PRUNABLE)})")
        rule = rule or {}
        extra = set(rule) - {"keep_days", "sacrificable_days"}
        if extra:
            raise ValueError(f"{source}: {table}: claves desconocidas {sorted(extra)}")
        tables[table] = Rule(keep_days=_days(rule.get("keep_days"), f"{table}.keep_days"),
                             sacrificable_days=_days(rule.get("sacrificable_days"), f"{table}.sacrificable_days"))
    tiles = raw.get("tiles") or {}
    max_gb = tiles.get("max_gb", base.tiles_max_gb)
    if max_gb is not None and (not isinstance(max_gb, (int, float)) or max_gb <= 0):
        raise ValueError(f"{source}: tiles.max_gb debe ser > 0 o null")
    disk = raw.get("disk") or {}
    warn = _ratio(disk.get("warn_used", base.disk_warn_used), "disk.warn_used")
    act = _ratio(disk.get("act_used", base.disk_act_used), "disk.act_used")
    if warn >= act:
        raise ValueError(f"{source}: disk.warn_used debe ser menor que disk.act_used")
    return RetentionConfig(tables=tables, tiles_max_gb=max_gb, disk_warn_used=warn, disk_act_used=act,
                           source=source)


def find_file(settings) -> Path | None:
    candidates = [settings.retention_file, paths.config_dir() / FILENAME, Path(settings.data_dir) / FILENAME]
    return next((Path(c) for c in candidates if c and Path(c).is_file()), None)


def load(settings) -> RetentionConfig:
    base = defaults(settings)
    path = find_file(settings)
    if path is None:
        return base
    return parse(yaml.safe_load(path.read_text(encoding="utf-8")), base, str(path))


def cutoffs(cfg: RetentionConfig, *, emergency: bool = False, now: datetime | None = None) -> dict[str, str]:
    """Instante de corte por tabla. Con `emergency` (disco por encima de act_used) cuentan las sacrificables."""
    now = now or utcnow()
    out = {}
    for table, rule in cfg.tables.items():
        days = rule.keep_days or math.inf
        if emergency and rule.sacrificable_days:
            days = min(days, rule.sacrificable_days)
        if days != math.inf:
            out[table] = iso(now - timedelta(days=days))
    return out


async def apply(store, cfg: RetentionConfig, *, emergency: bool = False, now: datetime | None = None) -> dict:
    return {table: await store.prune(table, before) for table, before in cutoffs(cfg, emergency=emergency,
                                                                                 now=now).items()}

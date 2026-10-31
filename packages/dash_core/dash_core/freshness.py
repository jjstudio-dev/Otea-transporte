"""Frescura real de los datos.

La frescura de una fuente sale de su última ingesta correcta (`ingest_runs`) y de los TTL del producto:
- `fresh`: más reciente que `fresh_s`;
- `stale`: entre `fresh_s` y `stale_s` (se sirve, con aviso);
- `expired`: más antiguo que `stale_s`;
- `unknown`: nunca se ha ingerido.

TTL de un producto, por este orden:
1. `freshness` en el plugin.yaml (clave `producto` o `fuente/producto`), en segundos: `{fresh: 900, stale: 3600}`.
2. Componentes declarativos: deducido de su `schedule` (fresco = 2 intervalos, stale = 6 intervalos).
3. Por defecto: 1 h / 6 h.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from .cron import parse_cron
from .envelope import Freshness
from .timeutil import parse_iso, utcnow


@dataclass(frozen=True)
class Ttl:
    fresh_s: int
    stale_s: int


DEFAULT_TTL = Ttl(3600, 6 * 3600)


def cron_interval_s(expr: str) -> int | None:
    """Intervalo medio entre ejecuciones de un cron de 5 campos (en segundos)."""
    try:
        fields = parse_cron(expr)
    except ValueError:
        return None
    minutes = len(fields.get("minute", range(60)))
    hours = len(fields.get("hour", range(24)))
    per_day = minutes * hours
    if "day" in fields or "weekday" in fields:  # mensual o semanal: aproximación por días activos
        days = len(fields.get("day", range(1, 32))) * len(fields.get("weekday", range(7))) / 7 / 31 * 30
        per_day *= max(days, 1) / 30
    return int(86400 / per_day) if per_day else None


class FreshnessPolicy:
    def __init__(self) -> None:
        self._ttl: dict[tuple[str | None, str], Ttl] = {}

    def set(self, product: str, ttl: Ttl, source: str | None = None) -> None:
        self._ttl[(source, product)] = ttl

    def ttl(self, source: str, product: str) -> Ttl:
        return self._ttl.get((source, product)) or self._ttl.get((None, product)) or DEFAULT_TTL

    @classmethod
    def from_manifests(cls, manifests: Iterable) -> "FreshnessPolicy":
        policy = cls()
        for m in manifests:
            for comp in m.components:
                interval = cron_interval_s(comp.get("schedule") or "")
                if interval:
                    policy.set(comp["id"], Ttl(2 * interval, 6 * interval), source=m.id)
            for key, spec in (m.freshness or {}).items():
                source, _, product = key.rpartition("/")
                ttl = Ttl(int(spec["fresh"]), int(spec["stale"]))
                policy.set(product, ttl, source=source or m.id)
        return policy


def _status(age_s: float, ttl: Ttl) -> str:
    if age_s <= ttl.fresh_s:
        return "fresh"
    return "stale" if age_s <= ttl.stale_s else "expired"


_RANK = {"fresh": 0, "stale": 1, "expired": 2, "unknown": 3}


def evaluate(summary: list[dict], policy: FreshnessPolicy, sources: Iterable[str], *,
             product: str | None = None, now: datetime | None = None) -> dict[str, Freshness]:
    """Frescura de cada fuente pedida. Sin `product`, la del producto más fresco de la fuente."""
    now = now or utcnow()
    out: dict[str, Freshness] = {}
    for source in sources:
        best: Freshness | None = None
        for row in summary:
            if row["source"] != source or (product and row["product"] != product):
                continue
            at = row.get("last_success_at")
            if not at:
                cand = Freshness(ingested_at=None, stale=True, status="unknown")
            else:
                ingested = parse_iso(at)
                age = max(0.0, (now - ingested).total_seconds())
                status = _status(age, policy.ttl(source, row["product"]))
                cand = Freshness(ingested_at=ingested, stale=status != "fresh", status=status, age_s=int(age))
            if best is None or _RANK[cand.status] < _RANK[best.status] or (
                    cand.status == best.status and (cand.age_s or 0) < (best.age_s or 0)):
                best = cand
        out[source] = best or Freshness(ingested_at=None, stale=True, status="unknown")
    return out


def warnings_for(freshness: dict[str, Freshness]) -> list[str]:
    msgs = []
    for source, f in freshness.items():
        if f.status in ("stale", "expired") and f.age_s is not None:
            msgs.append(f"Datos de {source} desactualizados (hace {f.age_s // 60} min)")
        elif f.status == "unknown":
            msgs.append(f"Aún no hay datos ingeridos de {source}")
    return msgs

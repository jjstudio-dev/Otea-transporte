from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel


class LicenseNotice(BaseModel):
    source: str
    license: str
    text: str
    url: str | None = None


class Freshness(BaseModel):
    ingested_at: datetime | None = None
    stale: bool = False
    #  (core_api 1.3): fresh | stale | expired | unknown, y edad en segundos
    status: str | None = None
    age_s: int | None = None


# Estado de la conexión a Internet en la petición en curso; lo fija el middleware de la API
CONNECTIVITY: ContextVar[str] = ContextVar("dt_connectivity", default="online")


def utcnow() -> datetime:
    return datetime.now(UTC)


def envelope(
    data: Any,
    *,
    sources: list[str] | None = None,
    freshness: dict[str, Freshness] | None = None,
    license_notices: list[LicenseNotice] | None = None,
    warnings: list[str] | None = None,
    connectivity: str | None = None,
    **extra_meta: Any,
) -> dict[str, Any]:
    """Contrato de respuesta común data/meta."""
    meta: dict[str, Any] = {
        "generated_at": utcnow().isoformat().replace("+00:00", "Z"),
        "sources": sources or [],
        "freshness": {k: v.model_dump(mode="json") for k, v in (freshness or {}).items()},
        "license_notices": [n.model_dump(mode="json") for n in (license_notices or [])],
        "connectivity": connectivity or CONNECTIVITY.get(),
        "warnings": warnings or [],
    }
    meta.update(extra_meta)
    return {"data": data, "meta": meta}

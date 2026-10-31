from collections.abc import Iterable

from fastapi import Request

from dash_core.envelope import Freshness
from dash_core.errors import ApiError
from dash_core.freshness import evaluate, warnings_for
from dash_core.timeutil import norm_iso

SUMMARY_CACHE_S = 10


async def freshness(request: Request, sources: Iterable[str], product: str | None = None
                    ) -> tuple[dict[str, Freshness], list[str]]:
    """ frescura real de las fuentes (última ingesta correcta + TTL) y avisos si no está fresca."""
    cache, store = request.app.state.cache, request.app.state.store
    summary = cache.get("freshness:summary")
    if summary is None:
        summary = await store.source_summary()
        cache.set("freshness:summary", summary, SUMMARY_CACHE_S)
    found = evaluate(summary, request.app.state.freshness_policy, sorted(set(sources)), product=product)
    return found, warnings_for(found)


async def get_location(request: Request, location_id: str) -> dict:
    loc = await request.app.state.store.get_location(location_id)
    if loc is None:
        raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
    return loc


def iso_param(value: str | None, name: str) -> str | None:
    if value is None or value == "":
        return None
    try:
        return norm_iso(value)
    except ValueError:
        raise ApiError(400, "INVALID_PARAMETER", f"Fecha inválida en {name}: {value!r}") from None


def bbox_param(value: str | None) -> tuple[float, float, float, float] | None:
    if not value:
        return None
    try:
        w, s, e, n = (float(v) for v in value.split(","))
    except ValueError:
        raise ApiError(400, "INVALID_PARAMETER", "bbox debe ser oeste,sur,este,norte") from None
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ApiError(400, "INVALID_PARAMETER", "bbox fuera de rango")
    return w, s, e, n


def csv_param(value: str | None) -> list[str] | None:
    return [v.strip() for v in value.split(",") if v.strip()] if value else None

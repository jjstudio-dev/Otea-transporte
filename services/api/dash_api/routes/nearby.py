"""/v1/nearby: lo importante cerca de las ubicaciones vigiladas, de todas las fuentes, en una lista."""

import asyncio
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from dash_core.envelope import envelope
from dash_core.nearby import NearbyItem, from_alert, from_event, place, rank
from dash_core.responses import ok
from dash_core.timeutil import iso, utcnow

from ._common import get_location

router = APIRouter(tags=["nearby"])
PROVIDER_TIMEOUT_S = 8.0
EVENT_DAYS = 3


async def _call(plugin_id: str, fn, locations: list[dict], radius_km: float | None):
    items = await asyncio.wait_for(fn(locations, radius_km), PROVIDER_TIMEOUT_S)
    for it in items:
        it.source = it.source or plugin_id
    return items


async def collect(app_state, locations: list[dict], *, radius_km: float | None = None, min_level: str = "yellow",
                  limit: int = 50) -> tuple[list[NearbyItem], list[str], set[str]]:
    """Lo importante cerca de `locations`: (elementos ordenados, avisos de proveedores, fuentes consultadas).

    La usan /v1/nearby y /v1/digest (el parte diario)."""
    store, registry = app_state.store, app_state.registry
    now = utcnow()

    def radius_for(loc: dict) -> float:
        return radius_km or loc.get("watch_radius_km") or 300

    # 1) Lo que aporta cada plugin (ctx.provide("nearby", fn)); uno lento o roto no tumba a los demás
    providers = [(p.id, p.ctx.capabilities["nearby"]) for p in registry.active() if "nearby" in p.ctx.capabilities]
    results = await asyncio.gather(*(_call(pid, fn, locations, radius_km) for pid, fn in providers),
                                   return_exceptions=True)
    items: list[NearbyItem] = []
    warnings: list[str] = []
    for (pid, _), res in zip(providers, results, strict=True):
        if isinstance(res, BaseException):
            warnings.append(f"{pid}: {type(res).__name__}")
        else:
            items.extend(res)
    own = {pid for pid, _ in providers}

    # 2) Avisos vigentes con punto o con ubicación (los de los plugins con proveedor ya van en su lista)
    for alert in await store.query_alerts(active_at=iso(now)):
        if alert["source"] not in own:
            items.extend(from_alert(alert))

    # 3) Eventos cercanos de los últimos días (terremotos, fuegos, GDACS, aviación…)
    seen: set[str] = set()
    for loc in locations:
        rows = await store.query_events(start=iso(now - timedelta(days=EVENT_DAYS)),
                                        near=(loc["lat"], loc["lon"], radius_for(loc)), limit=500)
        for ev in rows:
            key = f"{ev['source']}:{ev['external_id']}"
            if ev["source"] in own or key in seen:
                continue
            seen.add(key)
            it = from_event(ev)
            if it:
                items.append(it)

    placed = [p for it in items if (p := place(it, locations, radius_for)) is not None]
    return rank(placed, now, min_level=min_level, limit=limit), warnings, own | {"alerts", "events"}


@router.get("/nearby", responses=ok(dict), summary="Lo importante cerca de tus ubicaciones (avisos, ríos, mar…)")
async def nearby(request: Request, location_id: str | None = None,
                 radius_km: Annotated[float | None, Query(gt=0, le=5000)] = None,
                 min_level: Literal["green", "yellow", "orange", "red"] = "yellow",
                 limit: Annotated[int, Query(ge=1, le=200)] = 50):
    store = request.app.state.store
    locations = [await get_location(request, location_id)] if location_id else await store.list_locations()
    if not locations:
        return envelope({"items": [], "locations": [], "sources": []})
    ranked, warnings, sources = await collect(request.app.state, locations, radius_km=radius_km,
                                              min_level=min_level, limit=limit)
    return envelope({"items": [it.to_dict() for it in ranked], "locations": [loc["id"] for loc in locations],
                     "sources": sorted(sources)}, warnings=warnings, total_count=len(ranked))

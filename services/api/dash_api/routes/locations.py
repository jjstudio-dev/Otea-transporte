from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from dash_core.envelope import envelope
from dash_core.errors import ApiError, SourceUnavailable
from dash_core.responses import Deleted, GeocodeResult, Location, ok

from ._common import get_location

router = APIRouter(tags=["locations"])


class LocationIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    country: str | None = None
    admin1: str | None = None
    timezone: str = "UTC"
    elevation_m: float | None = None
    watch_radius_km: int = Field(300, ge=10, le=3000)


@router.get("/locations", responses=ok(list[Location]))
async def list_locations(request: Request):
    return envelope(await request.app.state.store.list_locations())


@router.post("/locations", status_code=201, responses=ok(Location, 201))
async def create_location(body: LocationIn, request: Request):
    loc = await request.app.state.store.add_location(**body.model_dump())
    # Los plugins reaccionan: relleno histórico, previsión inmediata, etc.
    request.app.state.bus.publish("location.created", loc)
    return envelope(loc)


@router.get("/locations/{location_id}", responses=ok(Location))
async def read_location(location_id: str, request: Request):
    return envelope(await get_location(request, location_id))


class LocationPatch(BaseModel):
    """Lo que se puede cambiar de una ubicación sin recrearla (Ajustes → Ubicaciones)."""
    name: str | None = Field(None, min_length=1, max_length=120)
    watch_radius_km: int | None = Field(None, ge=10, le=3000)
    sort_order: int | None = Field(None, ge=0, le=10000)


@router.patch("/locations/{location_id}", responses=ok(Location))
async def update_location(location_id: str, body: LocationPatch, request: Request):
    await get_location(request, location_id)
    await request.app.state.store.update_location(location_id, **body.model_dump(exclude_none=True))
    return envelope(await get_location(request, location_id))


@router.delete("/locations/{location_id}", responses=ok(Deleted))
async def delete_location(location_id: str, request: Request):
    loc = await get_location(request, location_id)
    await request.app.state.store.delete_location(location_id)
    request.app.state.bus.publish("location.deleted", loc)
    return envelope({"deleted": location_id, "note": "El historial de la celda se conserva"})


@router.get("/geocode", responses=ok(list[GeocodeResult]))
async def geocode(request: Request, q: Annotated[str, Query(min_length=2, max_length=100)],
                  count: Annotated[int, Query(ge=1, le=20)] = 8):
    fn = request.app.state.registry.capability("geocode")
    if fn is None:
        raise ApiError(503, "NO_PROVIDER", "Ningún plugin activo ofrece geocodificación")
    try:
        results, notice = await fn(q, count)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - sin red o proveedor caído: 503 controlado, nunca 500
        raise SourceUnavailable("geocode", type(exc).__name__) from exc
    return envelope(results, license_notices=[notice] if notice else [])

"""Mareógrafos: nivel del mar medido en las costas de España (vía la monitorización COI/UNESCO).

Fuente: `ioc-sealevelmonitoring.org/service.php` (JSON, sin key; VLIZ/IOC), verificada el 27-10-2026.
- `query=stationlist&showall=a` lista todas las estaciones del mundo (1.900); aquí se queda con `country=ESP`. Una
  estación puede repetirse (una fila por sensor/organismo) y trae el sensor de nivel (`sensor`).
- `query=data&code=<código>&timestart=…&timestop=…` devuelve filas `{slevel (m), stime (UTC), sensor}` cada minuto;
  una estación puede mezclar sensores (presión `atm`, batería `bat`): se usa solo el de la lista.
Condiciones: datos tal como llegan, sin control de calidad; sin fines comerciales; citar a VLIZ/COI. EMODnet Physics
(ERDDAP) y PORTUS no sirven: el primero no tiene datos posteriores a 2024 y PORTUS respondió 503 (27-10-2026).
"""

import asyncio
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi import Path as PathParam

from dash_core.sdk import (
    ApiError,
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    utcnow,
)

from .normalize import distance_km, pick_stations, station_record

SOURCE = "mareografos"
BASE = "https://www.ioc-sealevelmonitoring.org/service.php"
WINDOW_H = 24
CONCURRENCY = 3
SNAPSHOT = "estaciones"
TTL_S = 6 * 3600
NOTICE = LicenseNotice(
    source=SOURCE, license="Uso no comercial; datos sin control de calidad",
    text="Sea level station monitoring facility · VLIZ / IOC-UNESCO (DOI 10.14284/482); datos de cada operador",
    url="https://www.ioc-sealevelmonitoring.org/disclaimer.php")


class MareografosPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._sem = asyncio.Semaphore(CONCURRENCY)
        ctx.add_task("nivel", self.poll, "5,35 * * * *", run_on_start=True)
        router = APIRouter()

        async def load() -> dict:
            snap = await ctx.store.get_snapshot(SOURCE, SNAPSHOT, allow_expired=True)
            if not snap:
                raise ApiError(404, "NOT_READY", "Todavía no se han leído los mareógrafos")
            return snap["data"]

        @router.get("/estaciones", summary="Mareógrafos de España con su último valor y tendencia")
        async def stations(lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
                           lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
                           radius_km: Annotated[float, Query(gt=0, le=3000)] = 3000,
                           limit: Annotated[int, Query(ge=1, le=100)] = 100):
            data = await load()
            rows = [{k: v for k, v in s.items() if k != "series"} for s in data["stations"]]
            if lat is not None and lon is not None:
                for r in rows:
                    r["distance_km"] = round(distance_km(lat, lon, r["lat"], r["lon"]), 1)
                rows = sorted((r for r in rows if r["distance_km"] <= radius_km), key=lambda r: r["distance_km"])
            return envelope(rows[:limit], sources=[SOURCE], license_notices=[NOTICE], total_count=len(rows),
                            freshness=await ctx.freshness([SOURCE]))

        @router.get("/estaciones/{codigo}", summary="Una estación con su serie de 24 h (cada 10 min)")
        async def station(codigo: Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_-]{1,16}$")]):
            data = await load()
            found = next((s for s in data["stations"] if s["code"] == codigo.lower()), None)
            if not found:
                raise ApiError(404, "NOT_FOUND", f"Estación desconocida: {codigo}")
            return envelope(found, sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE]))

        ctx.add_router(router)

    async def _get(self, run, **params) -> list:
        async with self._sem:
            resp = await self.ctx.http.get(BASE, params={**params, "format": "json"})
        run.calls += 1
        if resp.status_code != 200:
            raise SourceUnavailable(SOURCE, f"HTTP {resp.status_code}")
        return resp.json()

    async def poll(self) -> None:
        now = utcnow()
        async with self.ctx.ingest(SOURCE, "nivel") as run:
            listing = pick_stations(await self._get(run, query="stationlist", showall="a"))
            if not listing:
                raise SourceUnavailable(SOURCE, "la lista de estaciones no trae ninguna de España")
            start = (now - timedelta(hours=WINDOW_H)).strftime("%Y-%m-%dT%H:%M:%S")
            stop = now.strftime("%Y-%m-%dT%H:%M:%S")

            async def one(st: dict) -> dict | None:
                try:
                    rows = await self._get(run, query="data", code=st["Code"], timestart=start, timestop=stop)
                except Exception:                      # una estación caída no tumba a las demás
                    return None
                return station_record(st, rows, now)

            records = [r for r in await asyncio.gather(*(one(s) for s in listing)) if r]
            if not records:
                raise SourceUnavailable(SOURCE, "ninguna estación devolvió datos")
            records.sort(key=lambda r: r["name"])
            await self.ctx.store.put_snapshot(SOURCE, SNAPSHOT, {"updated_at": iso(now), "stations": records}, TTL_S)
            run.add(IngestResult(read=len(listing), accepted=len(records)))


def create_plugin() -> Plugin:
    return MareografosPlugin()

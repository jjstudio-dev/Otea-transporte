"""Aeropuertos de España con su METAR: OurAirports (directorio) y aviationweather.gov (observación).

Fuentes verificadas el 01-11-2026: el CSV de OurAirports es público y pesa ~12 MB (se descarga una vez a la
semana y se queda con los aeropuertos grandes y medianos de España); la API de METAR de NOAA responde con JSON
sin clave a una lista de OACI separada por comas. La estación sin METAR reciente sale con `metar: null`.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from dash_core.sdk import (
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    utcnow,
)

from .normalize import join, parse_airports, parse_metar

SOURCE = "aeropuertos"
AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
METAR_URL = "https://aviationweather.gov/api/data/metar"
DIRECTORY_TTL_S = 15 * 86400
METAR_TTL_S = 3 * 3600
NOTICES = [
    LicenseNotice(source="ourairports", license="Dominio público", text="Aeropuertos: OurAirports",
                  url="https://ourairports.com/data/"),
    LicenseNotice(source="aviationweather", license="Datos abiertos de NOAA",
                  text="METAR: NOAA Aviation Weather Center", url="https://aviationweather.gov/data/api/"),
]


class AeropuertosPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("directorio", self.update_directory, "30 4 * * 1", run_on_start=True)
        ctx.add_task("metar", self.update_metar, "*/30 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("", summary="Aeropuertos de España con su último METAR")
        async def listing(con_metar: Annotated[bool, Query()] = False):
            snap = await ctx.store.get_snapshot(SOURCE, "metar", allow_expired=True)
            if not snap:
                return envelope({"status": "pending", "items": []}, sources=[SOURCE], license_notices=NOTICES)
            items = snap["data"]["items"]
            if con_metar:
                items = [i for i in items if i["metar"]]
            return envelope({"status": "ok", "updated_at": snap["data"]["updated_at"], "items": items},
                            total_count=len(items), sources=[SOURCE], license_notices=NOTICES,
                            freshness=await ctx.freshness([SOURCE], "metar"))

        ctx.add_router(router)

    async def update_directory(self) -> None:
        async with self.ctx.ingest(SOURCE, "directorio") as run:
            resp = await self.ctx.http.get(AIRPORTS_URL)
            run.calls += 1
            if resp.status_code != 200:
                raise SourceUnavailable(SOURCE, f"OurAirports HTTP {resp.status_code}")
            airports = parse_airports(resp.text)
            await self.ctx.store.put_snapshot(SOURCE, "directorio", airports, DIRECTORY_TTL_S)
            run.add(IngestResult(read=len(airports), accepted=len(airports)))

    async def update_metar(self) -> None:
        async with self.ctx.ingest(SOURCE, "metar") as run:
            snap = await self.ctx.store.get_snapshot(SOURCE, "directorio", allow_expired=True)
            if not snap:
                await self.update_directory()
                snap = await self.ctx.store.get_snapshot(SOURCE, "directorio", allow_expired=True)
            airports = snap["data"] if snap else []
            if not airports:
                raise SourceUnavailable(SOURCE, "sin directorio de aeropuertos")
            ids = ",".join(a["icao"] for a in airports)
            resp = await self.ctx.http.get(METAR_URL, params={"ids": ids, "format": "json"})
            run.calls += 1
            if resp.status_code == 204:                              # sin ningún METAR reciente: no es un error
                reports = []
            elif resp.status_code == 200:
                reports = resp.json()
            else:
                raise SourceUnavailable(SOURCE, f"aviationweather HTTP {resp.status_code}")
            items = join(airports, parse_metar(reports))
            await self.ctx.store.put_snapshot(SOURCE, "metar", {"updated_at": iso(utcnow()), "items": items},
                                              METAR_TTL_S)
            run.add(IngestResult(read=len(reports), accepted=sum(1 for i in items if i["metar"])))


def create_plugin() -> Plugin:
    return AeropuertosPlugin()

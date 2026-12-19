"""Bicis compartidas de las grandes ciudades de España (BiciMAD, Bicing, Valenbisi, Sevici…) vía CityBikes.

CityBikes (api.citybik.es/v2, verificada el 01-11-2026) agrupa las redes en un solo formato abierto: una petición
por red devuelve todas sus estaciones con bicis y huecos libres. Una red caída no tumba a las demás: se salta y el
fallo queda en el aviso; solo si caen todas la ingesta falla.
"""

from fastapi import APIRouter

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

from .normalize import NETWORKS, parse_network, summarize

SOURCE = "citybikes"
URL = "https://api.citybik.es/v2/networks/{id}"
SNAPSHOT_TTL_S = 3 * 3600
NOTICE = LicenseNotice(source=SOURCE, license="Datos abiertos de cada operador, agregados por CityBikes",
                       text="Bicis: CityBikes y los operadores de cada red", url="https://citybik.es/")


class BicisPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("estaciones", self.ingest, "*/10 * * * *", run_on_start=True)
        router = APIRouter()

        async def snapshot() -> dict | None:
            snap = await ctx.store.get_snapshot("bicis", "estaciones", allow_expired=True)
            return snap["data"] if snap else None

        @router.get("/estaciones", summary="Estaciones de bici compartida con bicis y huecos libres")
        async def stations(red: str | None = None):
            data = await snapshot()
            if not data:
                return envelope({"status": "pending", "items": []}, sources=[SOURCE], license_notices=[NOTICE])
            items = [s for s in data["items"] if red in (None, s["network"])]
            return envelope({"status": "ok", "updated_at": data["updated_at"], "items": items}, total_count=len(items),
                            sources=[SOURCE], license_notices=[NOTICE], warnings=data.get("failed") or [],
                            freshness=await ctx.freshness([SOURCE], "estaciones"))

        @router.get("/puntos", summary="Dónde hay puntos de bici: solo posición y nombre (ligero, sin bicis libres)")
        async def points(red: str | None = None):
            data = await snapshot()
            if not data:
                return envelope({"status": "pending", "items": []}, sources=[SOURCE], license_notices=[NOTICE])
            items = [{"id": s["id"], "network": s["network"], "city": s["city"], "name": s["name"],
                      "lat": s["lat"], "lon": s["lon"]} for s in data["items"] if red in (None, s["network"])]
            return envelope({"status": "ok", "updated_at": data["updated_at"], "items": items}, total_count=len(items),
                            sources=[SOURCE], license_notices=[NOTICE], warnings=data.get("failed") or [])

        @router.get("/redes", summary="Totales por red (ciudad, estaciones, bicis y huecos libres)")
        async def networks():
            data = await snapshot()
            if not data:
                return envelope({"status": "pending", "networks": []}, sources=[SOURCE], license_notices=[NOTICE])
            return envelope({"status": "ok", "updated_at": data["updated_at"], "networks": data["networks"]},
                            sources=[SOURCE], license_notices=[NOTICE], warnings=data.get("failed") or [],
                            freshness=await ctx.freshness([SOURCE], "estaciones"))

        ctx.add_router(router)

    async def ingest(self) -> None:
        async with self.ctx.ingest(SOURCE, "estaciones") as run:
            items, failed = [], []
            for network_id, city in NETWORKS.items():
                resp = await self.ctx.http.get(URL.format(id=network_id))
                run.calls += 1
                if resp.status_code != 200:
                    failed.append(f"{city}: HTTP {resp.status_code}")
                    continue
                items += parse_network(resp.json(), network_id, city)
            if not items:
                raise SourceUnavailable(SOURCE, "ninguna red de bicis responde: " + "; ".join(failed))
            data = {"updated_at": iso(utcnow()), "items": items, "networks": summarize(items), "failed": failed}
            await self.ctx.store.put_snapshot("bicis", "estaciones", data, SNAPSHOT_TTL_S)
            run.add(IngestResult(read=len(items), accepted=len(items)))


def create_plugin() -> Plugin:
    return BicisPlugin()

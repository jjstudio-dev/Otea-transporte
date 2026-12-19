"""MeteoGalicia: observación horaria de ~155 estaciones de Galicia (servizos.meteogalicia.gal, sin clave).

Dos peticiones verificadas el 01-11-2026: el listado de estaciones (con coordenadas) y las últimas lecturas horarias de
todas ellas. Las posiciones salen del listado, que cambia poco: se guarda y se renueva cada dos días.
"""

from fastapi import APIRouter

from dash_core.sdk import CoreContext, LicenseNotice, Plugin, SourceUnavailable, envelope

from .normalize import SOURCE, normalize_observations, parse_stations

BASE = "https://servizos.meteogalicia.gal/mgrss/observacion"
NOTICE = LicenseNotice(source=SOURCE, license="Licencia de uso de MeteoGalicia (reutilización con atribución)",
                       text="Fonte: MeteoGalicia", url="https://www.meteogalicia.gal/")
STATIONS_TTL_S = 2 * 86400


class MeteoGaliciaPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("observaciones", self.ingest, "12,42 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/stations", summary="Estaciones de MeteoGalicia con su última lectura (GeoJSON)")
        async def stations():
            snap = await ctx.store.get_snapshot(SOURCE, "latest", allow_expired=True)
            items = list((snap or {}).get("data", {}).values())
            features = [{"type": "Feature", "id": s["id"], "properties": s,
                         "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]}} for s in items]
            return {"type": "FeatureCollection", "features": features,
                    "meta": envelope(None, sources=[SOURCE], license_notices=[NOTICE],
                                     total_count=len(features))["meta"]}

        ctx.add_router(router)

    async def _json(self, name: str, run):
        resp = await self.ctx.http.get(f"{BASE}/{name}.action")
        run.calls += 1
        if resp.status_code != 200:
            raise SourceUnavailable(SOURCE, f"{name}: HTTP {resp.status_code}")
        return resp.json()

    async def ingest(self) -> None:
        async with self.ctx.ingest(SOURCE, "observaciones") as run:
            snap = await self.ctx.store.get_snapshot(SOURCE, "stations")
            if snap:
                stations = {int(k): v for k, v in snap["data"].items()}
            else:
                stations = parse_stations(await self._json("listaEstacionsMeteo", run))
                await self.ctx.store.put_snapshot(SOURCE, "stations", stations, STATIONS_TTL_S)
            obs, latest = normalize_observations(await self._json("ultimosHorariosEstacions", run), stations)
            run.add(await self.ctx.store.upsert_observations(obs))
            await self.ctx.store.put_snapshot(SOURCE, "latest", latest, 6 * 3600)


def create_plugin() -> Plugin:
    return MeteoGaliciaPlugin()

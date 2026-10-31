"""Mapas base: las teselas son declarativas (plugin.yaml); este código solo añade la fecha de la foto de Esri.

Esri World Imagery mezcla fotos de años distintos según la zona y el zoom. Su capa de metadatos «Citations»
(MapServer/4, sin key, verificada el 29-10-2026) dice qué fuente se dibuja en cada punto y nivel, con su fecha. El
navegador no puede consultarla (CSP), así que la pide este plugin y la guarda un día en memoria.
"""

import time

from fastapi import APIRouter, Query

from dash_core.sdk import CoreContext, LicenseNotice, Plugin, SourceUnavailable, envelope

from .normalize import pick_source

SOURCE = "esri-imagery"
CITATIONS = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/4/query"
NOTICES = [LicenseNotice(source=SOURCE, license="Condiciones de Esri", text="Esri World Imagery",
                         url="https://www.esri.com/en-us/legal/terms/full-master-agreement")]
TTL_S = 86400
MAX_CACHED = 512


class BasemapsPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._cache: dict[tuple, tuple[float, dict]] = {}
        router = APIRouter()

        @router.get("/fecha", summary="Fecha y fuente de la foto de Esri en un punto y nivel de zoom")
        async def imagery_date(lat: float = Query(ge=-85, le=85), lon: float = Query(ge=-180, le=180),
                               level: int = Query(ge=0, le=23, description="Nivel de teselas de 256 px")):
            return envelope(await self.imagery_date(lat, lon, level), sources=[SOURCE], license_notices=NOTICES)

        ctx.add_router(router)

    async def imagery_date(self, lat: float, lon: float, level: int) -> dict:
        key = (round(lat, 2), round(lon, 2))        # ~1 km: una foto de Esri cubre mucho más
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit is None or now - hit[0] > TTL_S:
            resp = await self.ctx.http.get(CITATIONS, params={
                "f": "json", "geometry": f"{key[1]},{key[0]}", "geometryType": "esriGeometryPoint", "inSR": 4326,
                "spatialRel": "esriSpatialRelIntersects", "returnGeometry": "false",
                "outFields": "SRC_DATE2,NICE_NAME,SRC_RES,MinMapLevel,MaxMapLevel"})
            if resp.status_code >= 400:
                raise SourceUnavailable(SOURCE, f"HTTP {resp.status_code}")
            payload = resp.json()
            if payload.get("error"):
                raise SourceUnavailable(SOURCE, "Esri no pudo dar los metadatos de la imagen")
            if len(self._cache) >= MAX_CACHED:
                self._cache.clear()
            hit = self._cache[key] = (now, payload)
        return {"lat": lat, "lon": lon, "level": level, "image": pick_source(hit[1], level)}


def create_plugin() -> BasemapsPlugin:
    return BasemapsPlugin()

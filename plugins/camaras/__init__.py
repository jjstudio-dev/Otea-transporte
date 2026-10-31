"""Cámaras: todas las cámaras y webcams públicas (tráfico, meteo, puertos, playas, ciudades) cerca de tus ubicaciones y
en el mapa. Es el único sitio por el que pasa la información de cámaras: el core no sabe nada de ellas.

Cada proveedor es un adaptador de `adapters/` (DGT, Madrid, Málaga, MeteoGalicia, Sierra Nevada, Turisme CV,
OpenStreetMap, AVAMET…) con su catálogo, su crédito y su licencia; se activa o no con un ajuste. Los que no tienen
licencia abierta clara salen desactivados y solo muestran la imagen con su crédito y enlace. Los ids llevan el prefijo
del proveedor (`dgt:176131`); el id antiguo de la DGT, sin prefijo, sigue funcionando. Cada catálogo se lee una vez al
día y se guarda en su propio snapshot. Las imágenes pasan por la ruta del plugin (la CSP de la web solo admite
imágenes propias) con una caché de 2 minutos y no se graban. Los proveedores de solo enlace (`kind: link`) no sirven
imagen y llevan el enlace de cada cámara y su `category` (puerto, playa, aeropuerto, ciudad, tiempo…); sus directorios
van en `data/` y los regeneran las herramientas `tools/camaras_*.py`. Las webcams de Windy necesitan una key y, como
los directos de YouTube, quedan para más adelante.
"""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from dash_core.sdk import ApiError, CoreContext, IngestResult, LicenseNotice, Plugin, SourceUnavailable, envelope

from .adapters import fetch, providers
from .adapters.base import IMAGE, nearest, sniff_image

log = logging.getLogger(__name__)
SOURCE = "camaras"
IMAGE_TTL_S = 120
LEGACY_PROVIDER = "dgt"  # ids sin prefijo anteriores a 
STATIC = {p.id for p in providers() if not p.hosts}      # sin hosts: su directorio va en `data/`, no hay ingesta


def notice(p) -> LicenseNotice:
    return LicenseNotice(source=SOURCE, license=p.license, text=p.credit, url=p.license_url or p.link)


class CamarasPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._static: dict[str, list[dict]] = {}
        ctx.add_task("catalogo", self.ingest, "35 4 * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/proveedores", summary="Proveedores de cámaras, su licencia y si están activos")
        async def providers_list():
            enabled = await self.enabled()
            counts: dict[str, int] = {}
            for c in await self.catalog():
                counts[c["provider"]] = counts.get(c["provider"], 0) + 1
            rows = [{"id": p.id, "name": p.name, "credit": p.credit, "license": p.license, "link": p.link,
                     "kind": p.kind, "enabled": p.id in enabled, "default_enabled": p.default_enabled,
                     "pages": p.pages, "cameras": counts.get(p.id, 0)} for p in providers()]
            return envelope(rows, sources=[SOURCE], license_notices=[notice(p) for p in providers() if p.id in enabled])

        @router.get("/cerca", summary="Cámaras más cercanas a una ubicación")
        async def near(location_id: str, limit: Annotated[int, Query(ge=1, le=24)] = 6,
                       radius_km: Annotated[float | None, Query(gt=0, le=500)] = None, provider: str | None = None,
                       kind: Literal["image", "link"] | None = None):
            loc = await ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            radius = radius_km or (await ctx.plugin_settings())["radius_km"]
            cams = [c for c in await self.catalog(provider) if not kind or c["kind"] == kind]
            return envelope(nearest(cams, loc["lat"], loc["lon"], radius, limit), sources=[SOURCE],
                            license_notices=await self.notices(cams))

        @router.get("/todas", summary="Todas las cámaras activas (para el mapa)")
        async def all_cameras(provider: str | None = None):
            cams = await self.catalog(provider)
            return envelope(cams, sources=[SOURCE], license_notices=await self.notices(cams), total_count=len(cams))

        @router.get("/{camera_id}/imagen", summary="Imagen actual de una cámara (caché de 2 minutos)")
        async def image(camera_id: str):
            camera_id = camera_id if ":" in camera_id else f"{LEGACY_PROVIDER}:{camera_id}"
            cam = next((c for c in await self.catalog() if c["id"] == camera_id), None)
            if cam is None:
                raise ApiError(404, "NOT_FOUND", f"Cámara desconocida: {camera_id}")
            if cam["kind"] != IMAGE or not cam.get("image_url"):
                raise ApiError(404, "NOT_FOUND", f"La cámara {camera_id} es solo un enlace: {cam['link']}")
            key = f"camaras:img:{camera_id}"
            cached = ctx.cache.get(key) if ctx.cache else None
            if cached is None:
                resp = await ctx.http.get(cam["image_url"])
                if resp.status_code != 200 or sniff_image(resp.content) is None:
                    raise SourceUnavailable(SOURCE, f"imagen {resp.status_code}")
                cached = resp.content
                if ctx.cache:
                    ctx.cache.set(key, cached, IMAGE_TTL_S)
            headers = {"Cache-Control": f"private, max-age={IMAGE_TTL_S}", "X-Image-Credit": _ascii(cam["credit"])}
            return Response(cached, media_type=sniff_image(cached), headers=headers)

        ctx.add_router(router)

    async def enabled(self) -> set[str]:
        settings = await self.ctx.plugin_settings()
        return {p.id for p in providers() if settings.get(p.id, p.default_enabled)}

    async def notices(self, cams: list[dict]) -> list[LicenseNotice]:
        used = {c["provider"] for c in cams}
        return [notice(p) for p in providers() if p.id in used]

    async def catalog(self, provider: str | None = None) -> list[dict]:
        """Cámaras de los proveedores activos (o de uno solo, si está activo)."""
        out: list[dict] = []
        for pid in sorted(await self.enabled()):
            if provider and pid != provider:
                continue
            if pid in STATIC:       # directorio que viaja en el repositorio: sin red ni snapshot
                if pid not in self._static:
                    self._static[pid] = await fetch(pid, None)
                out += self._static[pid]
                continue
            snap = await self.ctx.store.get_snapshot(SOURCE, f"catalog:{pid}", allow_expired=True)
            out += (snap or {}).get("data") or []
        return out

    async def ingest(self) -> None:
        enabled = {pid for pid in await self.enabled() if pid not in STATIC}
        async with self.ctx.ingest(SOURCE, "catalogo") as run:
            failed = 0
            for pid in sorted(enabled):
                try:
                    cams = await fetch(pid, self.ctx.http)
                except Exception as exc:  # un proveedor caído no tumba a los demás
                    failed += 1
                    log.warning("camaras: %s no disponible: %s", pid, exc)
                    continue
                run.calls += 1
                await self.ctx.store.put_snapshot(SOURCE, f"catalog:{pid}", cams, 3 * 86400)
                run.add(IngestResult(read=len(cams), accepted=len(cams)))
            if enabled and failed == len(enabled):
                raise SourceUnavailable(SOURCE, "ningún proveedor de cámaras responde")


def _ascii(text: str) -> str:
    return text.encode("ascii", "replace").decode()


def create_plugin() -> Plugin:
    return CamarasPlugin()

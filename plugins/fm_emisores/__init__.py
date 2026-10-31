"""Emisores de FM local y municipal del Ministerio: capa del mapa y los más cercanos a cada ubicación.

Los datos salen de los .xls que el Ministerio publica por comunidad (ver normalize.py). El addon trae una copia
(`data/emisores.json`, generada con `tools/fm_directorio.py`) y, si la actualización está activada, vuelve a leer los
ficheros cada `update_every_days` días (30 por defecto): una tarea diaria comprueba la edad de la última lectura y solo
descarga cuando toca. Lo leído se guarda como instantánea y gana a la copia del paquete.
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query

from dash_core.sdk import (
    ApiError,
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    parse_iso,
    utcnow,
)

from .normalize import group_sites, nearest, parse_sheet, read_xls, xls_links

SOURCE = "fm_emisores"
PRODUCT = "directory"
DATA = Path(__file__).parent / "data" / "emisores.json"
BASE = "https://digital.gob.es"
PAGE = (BASE + "/telecomunicaciones-infraestructuras-digitales/areas-interes/espectro-radioelectrico/"
        "servicio-radiodifusion-sonora-tv/estaciones-radiodifusion-fm/")
PAGES = {"local": PAGE + "fm-local", "municipal": PAGE + "fm-municipal"}
SNAPSHOT_TTL_S = 400 * 86400
PAUSE_S = 0.5
NOTICE = LicenseNotice(
    source=SOURCE, license="Reutilización de información del sector público (Ley 37/2007)",
    text="Ministerio para la Transformación Digital y de la Función Pública · estaciones de radiodifusión FM. "
         "Directorio: puede no reflejar altas y bajas recientes",
    url=PAGES["local"])


class FmEmisoresPlugin(Plugin):
    PAUSE_S = PAUSE_S

    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        empty = {"sites": [], "generated": None}
        self.shipped = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else empty
        ctx.add_task("update", self.update, "41 3 * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/emisores", summary="Emplazamientos de emisores FM, los más cercanos primero")
        async def listing(location_id: str | None = None,
                          lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
                          lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
                          radius_km: Annotated[float, Query(gt=0, le=3000)] = 60,
                          bbox: Annotated[str | None, Query(description="oeste,sur,este,norte")] = None,
                          limit: Annotated[int, Query(ge=1, le=5000)] = 10):
            doc = await self._doc()
            sites = doc["sites"]
            if not sites:
                raise ApiError(404, "NOT_READY", "Falta el directorio: python tools/fm_directorio.py")
            if location_id:
                loc = await ctx.store.get_location(location_id)
                if loc is None:
                    raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
                lat, lon = loc["lat"], loc["lon"]
            if bbox:
                w, s, e, n = (float(v) for v in bbox.split(","))
                rows = [x for x in sites if w <= x["lon"] <= e and s <= x["lat"] <= n][:limit]
            elif lat is not None and lon is not None:
                rows = nearest(sites, lat, lon, radius_km, limit)
            else:
                rows = sites[:limit]
            opts = await ctx.plugin_settings()
            return envelope(rows, sources=[SOURCE], license_notices=[NOTICE], total_count=len(sites),
                            generated=doc.get("generated"), layer_enabled=opts["map_layer"])

        ctx.add_router(router)

    async def _doc(self) -> dict:
        snap = await self.ctx.store.get_snapshot(SOURCE, PRODUCT, allow_expired=True)
        return snap["data"] if snap else self.shipped

    async def update(self, now: datetime | None = None, *, force: bool = False) -> bool:
        """Lee los ficheros del Ministerio si la actualización está activada y toca. Devuelve si descargó."""
        now = now or utcnow()
        opts = await self.ctx.plugin_settings()
        if not opts["update_enabled"] and not force:
            return False
        snap = await self.ctx.store.get_snapshot(SOURCE, PRODUCT, allow_expired=True)
        wait = opts["update_every_days"] * 86400
        if snap and not force and (now - parse_iso(snap["data"]["fetched_at"])).total_seconds() < wait:
            return False
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            rows, files, dropped = [], [], 0
            for kind, url in PAGES.items():
                page = await self.ctx.http.get(url)
                run.calls += 1
                if page.status_code >= 500:
                    raise SourceUnavailable(SOURCE, f"HTTP {page.status_code} en {url}")
                page.raise_for_status()
                for link in xls_links(page.text):
                    full = link if link.startswith("http") else BASE + link
                    await asyncio.sleep(self.PAUSE_S)
                    resp = await self.ctx.http.get(full)
                    run.calls += 1
                    resp.raise_for_status()
                    try:
                        sheet = read_xls(resp.content)
                    except ImportError:
                        raise SourceUnavailable(SOURCE, "Falta xlrd para leer los .xls: pip install xlrd") from None
                    got, bad = parse_sheet(sheet)
                    rows += got
                    dropped += bad
                    files.append({"kind": kind, "url": full, "rows": len(got)})
            sites = group_sites(rows)
            if len(sites) < 0.5 * len(self.shipped["sites"]):      # el Ministerio cambió el formato o falló: no se pisa
                self.ctx.log.warning("fm_emisores: solo %d emplazamientos (la copia del paquete tiene %d): se conserva "
                                     "lo anterior", len(sites), len(self.shipped["sites"]))
                run.add(IngestResult(read=len(rows), accepted=0))
                return False
            await self.ctx.store.put_snapshot(SOURCE, PRODUCT, {
                "fetched_at": iso(now), "generated": iso(now)[:10], "count": len(sites), "rows": len(rows),
                "dropped_rows": dropped, "files": files, "sites": sites}, SNAPSHOT_TTL_S)
            run.add(IngestResult(read=len(rows), accepted=len(sites)))
        return True


def create_plugin() -> Plugin:
    return FmEmisoresPlugin()

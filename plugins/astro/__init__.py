"""Astronomía local: Sol, crepúsculos, Luna y pasos de satélites calculados con skyfield.

La efeméride JPL DE421 (17 MB, 1900–2050) se descarga una vez a <data_dir>/astro/de421.bsp; después todo se
calcula sin red. Los elementos orbitales salen de la caché del addon `celestrak` en el almacén (solo lectura),
así que los pasos también funcionan sin conexión mientras los TLE sean recientes (unos días).
"""

import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Query

from dash_core.sdk import ApiError, CoreContext, LicenseNotice, Plugin, SourceUnavailable, envelope, utcnow

SOURCE = "astro"
EPHEMERIS_URL = "https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp"
NOTICE = LicenseNotice(source=SOURCE, license="public-domain",
                       text="Cálculo local con skyfield y la efeméride JPL DE421 (NASA/JPL)",
                       url="https://rhodesmill.org/skyfield/")
Lat = Annotated[float, Query(ge=-90, le=90)]
Lon = Annotated[float, Query(ge=-180, le=180)]


def _check_spk(path: Path) -> None:
    """La descarga debe ser un SPK válido con la Tierra, el Sol y la Luna (DE421 o un extracto)."""
    from skyfield.api import load_file
    eph = load_file(str(path))
    try:
        for body in ("earth", "sun", "moon"):
            eph[body]
    finally:
        eph.close()


class AstroPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self.path = Path(ctx.settings.data_dir) / "astro" / "de421.bsp"
        self._eph = None
        ctx.add_task("ephemeris", self.ensure_ephemeris, "0 4 * * 1", run_on_start=True)
        ctx.add_router(self._sky_router())                       # read:weather (route_scope)
        ctx.add_router(self._passes_router(), scope="read:tracks")

    # ------------------------------------------------------------------ efeméride
    async def ensure_ephemeris(self) -> None:
        """Descarga DE421 si falta (no es una ingesta: el plugin solo lee el almacén)."""
        if self.path.is_file():
            return
        resp = await self.ctx.http.get(EPHEMERIS_URL)
        resp.raise_for_status()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name("de421.descarga.bsp")   # skyfield exige la extensión .bsp
        tmp.write_bytes(resp.content)
        try:
            await asyncio.to_thread(_check_spk, tmp)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        tmp.replace(self.path)
        self._eph = None
        self.ctx.log.info("efeméride descargada en %s (%d bytes)", self.path, len(resp.content))

    def ephemeris(self):
        if self._eph is None:
            if not self.path.is_file():
                raise SourceUnavailable(SOURCE, "efeméride DE421 aún no descargada (se descarga al arrancar con red)")
            from skyfield.api import load_file
            self._eph = load_file(str(self.path))
        return self._eph

    async def _point(self, location_id: str | None, lat: float | None, lon: float | None,
                     tz: str | None) -> tuple[float, float, str]:
        if location_id:
            loc = await self.ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            return loc["lat"], loc["lon"], tz or loc.get("timezone") or "UTC"
        if lat is None or lon is None:
            raise ApiError(400, "INVALID_PARAMETER", "Indica location_id o lat y lon")
        return lat, lon, tz or "UTC"

    # ------------------------------------------------------------------ rutas
    def _sky_router(self) -> APIRouter:
        from . import calc
        router = APIRouter()

        @router.get("/sun-moon", summary="Orto, ocaso, crepúsculos, Luna y próximas fases de un día local")
        async def sun_moon(location_id: str | None = None, lat: Lat | None = None, lon: Lon | None = None,
                           day: Annotated[date | None, Query(alias="date")] = None,
                           tz: str | None = None, days: Annotated[int, Query(ge=1, le=31)] = 1):
            plat, plon, ptz = await self._point(location_id, lat, lon, tz)
            try:
                zone = ZoneInfo(ptz)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ApiError(400, "INVALID_PARAMETER", f"Zona horaria desconocida: {ptz}") from exc
            eph = self.ephemeris()
            first = day or datetime.now(zone).date()

            def compute():
                return {"days": [calc.sun_moon(eph, plat, plon, first + timedelta(days=i), ptz) for i in range(days)],
                        "moon_phases": calc.next_moon_phases(eph, datetime.now(zone), 35)}
            return envelope(await asyncio.to_thread(compute), sources=[SOURCE], license_notices=[NOTICE])

        @router.get("/sky-now", summary="Dónde están ahora el Sol, la Luna y un satélite (acimut y elevación)")
        async def sky_now(location_id: str | None = None, lat: Lat | None = None, lon: Lon | None = None,
                          norad: Annotated[int, Query(ge=1)] = 25544, group: str = "stations"):
            plat, plon, _ = await self._point(location_id, lat, lon, None)
            snap = await self.ctx.store.get_snapshot("celestrak", f"gp:{group}", allow_expired=True)
            tle = next((s for s in (snap or {}).get("data", []) if s.get("norad") == norad), None)
            eph, now = self.ephemeris(), utcnow()
            data = await asyncio.to_thread(calc.sky_now, eph, plat, plon, now, tle)
            stale = bool(tle and snap.get("expired"))
            warnings = ["Elementos orbitales caducados: el satélite pierde precisión"] if stale else []
            return envelope(data, sources=[SOURCE] + (["celestrak"] if tle else []), license_notices=[NOTICE],
                            warnings=warnings)

        return router

    def _passes_router(self) -> APIRouter:
        from . import calc
        router = APIRouter()

        @router.get("/passes", summary="Pasos de satélites sobre un punto (TLE de la caché de celestrak)")
        async def passes(location_id: str | None = None, lat: Lat | None = None, lon: Lon | None = None,
                         group: str = "stations", norad: Annotated[list[int] | None, Query()] = None,
                         hours: Annotated[int, Query(ge=1, le=240)] = 48,
                         min_elevation: Annotated[float, Query(ge=0, le=90)] = 10.0,
                         visible_only: bool = False):
            plat, plon, _ = await self._point(location_id, lat, lon, None)
            snap = await self.ctx.store.get_snapshot("celestrak", f"gp:{group}", allow_expired=True)
            if not snap:
                raise SourceUnavailable(SOURCE, f"sin elementos orbitales del grupo {group} (addon celestrak)")
            wanted = set(norad or [25544])                          # por defecto, la ISS
            tles = [s for s in snap["data"] if s.get("norad") in wanted]
            eph = self.ephemeris()
            start = utcnow()

            def compute():
                found = [p for tle in tles for p in calc.passes(eph, tle, plat, plon, start, hours, min_elevation)]
                return sorted((p for p in found if p["visible"] or not visible_only), key=lambda p: p["rise"])
            warnings = ["Elementos orbitales caducados: los pasos pierden precisión"] if snap.get("expired") else []
            return envelope(await asyncio.to_thread(compute), sources=[SOURCE, "celestrak"],
                            license_notices=[NOTICE], warnings=warnings)

        return router


def create_plugin() -> Plugin:
    return AstroPlugin()

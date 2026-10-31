"""Espacio: próximos lanzamientos del mundo y posibilidad de ver auroras desde cada ubicación.

- Launch Library 2 (The Space Devs, sin key, verificada el 21-10-2026): el plan gratuito permite 15 peticiones por
  hora, así que se pide cada 2 horas. Se marcan los lanzamientos con la base a menos de 1500 km de una ubicación.
- NOAA SWPC OVATION (dominio público): probabilidad de aurora en una malla de 1° cada 30 min. Si de noche llega al
  10 % en el cielo visible desde una ubicación, sale en «Lo importante cerca».
"""

import math
from datetime import timedelta

from fastapi import APIRouter

from dash_core.sdk import CoreContext, IngestResult, LicenseNotice, NearbyItem, Plugin, envelope, iso, parse_iso, utcnow

from .normalize import AURORA_MIN_PCT, NEAR_PAD_KM, aurora_chance, aurora_grid, distance_km, launches

SOURCE = "espacio"
LL2 = "https://ll.thespacedevs.com/2.3.0/launches/upcoming/"
OVATION = "https://services.swpc.noaa.gov/json/ovation_aurora_latest.json"
NOTICES = [LicenseNotice(source="ll2", license="Uso libre con atribución", text="Launch Library 2 · The Space Devs",
                         url="https://thespacedevs.com/llapi"),
           LicenseNotice(source="swpc", license="dominio público", text="NOAA SWPC OVATION",
                         url="https://www.swpc.noaa.gov/products/aurora-30-minute-forecast")]


def is_night(lat: float, lon: float, when) -> bool:
    """De noche aproximada: el Sol bajo el horizonte (declinación y ángulo horario, sin refracción)."""
    doy = when.timetuple().tm_yday
    decl = math.radians(-23.44 * math.cos(math.radians(360 / 365 * (doy + 10))))
    hour = when.hour + when.minute / 60 + lon / 15
    ha = math.radians(15 * (hour - 12))
    phi = math.radians(lat)
    return math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(ha) < -0.1


class EspacioPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("launches", self.ingest_launches, "5 */2 * * *", run_on_start=True)
        ctx.add_task("aurora", self.ingest_aurora, "*/30 * * * *", run_on_start=True)
        ctx.provide("nearby", self.nearby)
        router = APIRouter()

        @router.get("/resumen", summary="Próximos lanzamientos y probabilidad de aurora en tus ubicaciones")
        async def summary():
            return envelope(await self.summary(), sources=[SOURCE], license_notices=NOTICES)

        ctx.add_router(router)

    async def ingest_launches(self) -> None:
        async with self.ctx.ingest(SOURCE, "launches") as run:
            resp = await self.ctx.http.get(LL2, params={"limit": 12, "mode": "normal"})
            run.calls += 1
            resp.raise_for_status()
            items = launches(resp.json())
            await self.ctx.store.put_snapshot(SOURCE, "launches", items, 6 * 3600)
            run.add(IngestResult(read=len(items), accepted=len(items)))

    async def ingest_aurora(self) -> None:
        async with self.ctx.ingest(SOURCE, "aurora") as run:
            resp = await self.ctx.http.get(OVATION)
            run.calls += 1
            resp.raise_for_status()
            grid = aurora_grid(resp.json())
            await self.ctx.store.put_snapshot(SOURCE, "aurora", grid, 3 * 3600)
            run.add(IngestResult(read=len(grid["cells"]), accepted=len(grid["cells"])))

    async def summary(self) -> dict:
        locs = await self.ctx.store.list_locations()
        ls = (await self.ctx.store.get_snapshot(SOURCE, "launches", allow_expired=True) or {}).get("data") or []
        grid = (await self.ctx.store.get_snapshot(SOURCE, "aurora", allow_expired=True) or {}).get("data") or {}
        for launch in ls:
            near = [(distance_km(launch["lat"], launch["lon"], loc["lat"], loc["lon"]), loc) for loc in locs
                    if launch.get("lat") is not None]
            best = min(near, key=lambda p: p[0], default=None)
            launch["near"] = ({"location_id": best[1]["id"], "name": best[1]["name"], "distance_km": round(best[0])}
                              if best and best[0] <= NEAR_PAD_KM else None)
        now = utcnow()
        aurora = [{"location_id": loc["id"], "name": loc["name"], "chance_pct": aurora_chance(grid.get("cells", []),
                                                                                               loc["lat"], loc["lon"]),
                   "night": is_night(loc["lat"], loc["lon"], now)} for loc in locs]
        return {"launches": ls, "aurora": {"observed_at": grid.get("observed_at"),
                                           "forecast_at": grid.get("forecast_at"), "locations": aurora}}

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        grid = (await self.ctx.store.get_snapshot(SOURCE, "aurora", allow_expired=True) or {}).get("data") or {}
        if not grid or (grid.get("forecast_at") and parse_iso(grid["forecast_at"]) < utcnow() - timedelta(hours=3)):
            return []
        now, out = utcnow(), []
        for loc in locations:
            pct = aurora_chance(grid.get("cells", []), loc["lat"], loc["lon"])
            if pct >= AURORA_MIN_PCT and is_night(loc["lat"], loc["lon"], now):
                out.append(NearbyItem(kind="aurora", title=f"Posible aurora desde {loc['name']} ({pct} %)",
                                      level="yellow", family="cielo",
                                      detail="Mira al horizonte hacia el polo, lejos de luces (NOAA OVATION)",
                                      location_id=loc["id"], lat=loc["lat"], lon=loc["lon"], observed_at=iso(now),
                                      id=f"espacio:aurora:{loc['id']}"))
        return out


def create_plugin() -> Plugin:
    return EspacioPlugin()

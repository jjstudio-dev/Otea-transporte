"""Nowcast: «lluvia en ~25 min» para cada ubicación, con la previsión cada 15 minutos de Open-Meteo.

Fuente: `minutely_15=precipitation` de la API de previsión de Open-Meteo (verificada el 21-10-2026; en Europa usa los
modelos de alta resolución). Cada 15 minutos, 3 horas por ubicación (peso 1 en la cuota de Open-Meteo). Se avisa en
«Lo importante cerca» si empieza a llover en la próxima hora. Es una previsión, no el radar: el radar animado está
en el mapa (addon rainviewer).
"""

from datetime import datetime

from fastapi import APIRouter

from dash_core.sdk import (
    ApiError,
    CoreContext,
    IngestResult,
    LicenseNotice,
    NearbyItem,
    Plugin,
    WeightedRateLimiter,
    envelope,
    iso,
    utcnow,
)

from .normalize import level, outlook, points

SOURCE = "nowcast"
PRODUCT = "minutely15"
URL = "https://api.open-meteo.com/v1/forecast"
TTL_S = 3600
NOTICE = LicenseNotice(source=SOURCE, license="CC-BY-4.0", text="Weather data by Open-Meteo.com",
                       url="https://open-meteo.com/")


class NowcastPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._limit = WeightedRateLimiter(30, 60)          # comparte la cuota de Open-Meteo: poco
        ctx.add_task("minutely15", self.ingest, "*/15 * * * *", run_on_start=True)
        ctx.provide("nearby", self.nearby)
        router = APIRouter()

        @router.get("/{location_id}", summary="Lluvia en las próximas 3 horas, cada 15 minutos")
        async def read(location_id: str):
            loc = await ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            return envelope(await self.view(loc), sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        ctx.add_router(router)

    async def _due(self) -> int | None:
        """Segundos entre ejecuciones si toca ya (ajuste `every_min`), o None. La última vez va en kv:
        vale entre reinicios y en la edición Pages, que lanza cada tarea en un proceso nuevo."""
        every_s = int((await self.ctx.plugin_settings())["every_min"]) * 60
        key, now = f"{SOURCE}:last-run", utcnow().timestamp()
        last = await self.ctx.store.kv_get(key)
        if last is not None and now - float(last) < every_s - 120:
            return None
        await self.ctx.store.kv_set(key, now)
        return every_s

    async def ingest(self) -> None:
        locs = await self.ctx.store.list_locations()
        every_s = await self._due() if locs else None
        if every_s is None:
            return
        ttl = max(TTL_S, every_s + 900)
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            for loc in locs:
                await self._limit.acquire(1.0)
                resp = await self.ctx.http.get(URL, params={
                    "latitude": round(loc["lat"], 4), "longitude": round(loc["lon"], 4), "timezone": "GMT",
                    "minutely_15": "precipitation", "forecast_minutely_15": 12, "past_minutely_15": 0})
                run.calls += 1
                resp.raise_for_status()
                await self.ctx.store.put_snapshot(SOURCE, loc["id"], {"points": points(resp.json()),
                                                                      "fetched_at": iso(utcnow())}, ttl)
                run.add(IngestResult(read=1, accepted=1))

    async def view(self, loc: dict, now: datetime | None = None) -> dict:
        snap = await self.ctx.store.get_snapshot(SOURCE, loc["id"])
        if not snap:
            return {"status": "pending", "location_id": loc["id"]}
        pts = snap["data"]["points"]
        return {**outlook(pts, now or utcnow()), "location_id": loc["id"], "points": pts,
                "fetched_at": snap["data"]["fetched_at"]}

    async def nearby(self, locations: list[dict], radius_km: float | None = None,
                     now: datetime | None = None) -> list[NearbyItem]:
        out = []
        for loc in locations:
            o = await self.view(loc, now)
            lv = level(o)
            if not lv:
                continue
            when = "Lloviendo ya" if o["raining"] else f"Lluvia en ~{o['starts_in_min']} min"
            out.append(NearbyItem(kind="rain_soon", title=f"{when} en {loc['name']}", level=lv, family="tiempo",
                                  detail=f"{o['mm_1h']:.1f} mm en la próxima hora, hasta {o['peak_mm_h']:.0f} mm/h",
                                  location_id=loc["id"], lat=loc["lat"], lon=loc["lon"],
                                  observed_at=iso(now or utcnow()), id=f"nowcast:{loc['id']}"))
        return out


def create_plugin() -> Plugin:
    return NowcastPlugin()

"""Nieve: estaciones de esquí con espesor, nieve nueva, cota de nieve, viento en cima y calidad de nieve estimada.

Fuente: previsión de Open-Meteo (sin key, CC BY 4.0; verificada el 21-10-2026) en dos puntos por estación (cota
base y cima, con `elevation=`), 3 días atrás y 7 de previsión, cada 3 h. Los puntos van de 20 en 20 en una sola
petición; Open-Meteo cuenta cada punto como una llamada. El estado real de las pistas no tiene API abierta
(ATUDEM, partes de cada estación): el widget enlaza la web oficial y no se hace scraping.

Estaciones: por defecto, las del catálogo (`estaciones.yaml`) a menos de `radius_km` (ajuste, 150 km) de alguna
ubicación; con `PUT /v1/x/nieve/seleccion` se elige la lista a mano (se guarda en `kv`).
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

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

from .normalize import (
    HOURLY_VARIABLES,
    ZONES,
    distance_km,
    load_catalog,
    nearby,
    point_series,
    points,
    station_summary,
)

SOURCE = "nieve"
PRODUCT = "snow"
URL = "https://api.open-meteo.com/v1/forecast"
NOTICE = LicenseNotice(source=SOURCE, license="CC-BY-4.0",
                       text="Weather data by Open-Meteo.com · calidad de nieve estimada por Otea",
                       url="https://open-meteo.com/")
SELECTION_KEY = "nieve:seleccion"
MAX_STATIONS = 20
BATCH_POINTS = 20
SNAPSHOT_TTL_S = 12 * 3600


class Selection(BaseModel):
    ids: list[str] | None = None      # None: vuelve a la selección automática por distancia


class NievePlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self.catalog = {st["id"]: st for st in load_catalog()}
        # La cuota de Open-Meteo es por IP y la comparten open-meteo y mar: aquí se usa poco
        self._per_minute = WeightedRateLimiter(60, 60)
        ctx.add_task("snow", self.ingest, "37 */3 * * *", run_on_start=True)
        ctx.subscribe("location.created", self.on_location_created)
        ctx.provide("nearby", self.nearby)                          # nevadas fuertes y viento en cima
        ctx.add_router(self._read_router())
        ctx.add_router(self._admin_router(), scope="admin")

    # ------------------------------------------------------------------ selección
    async def selection(self) -> tuple[list[str], bool]:
        """(ids elegidos, si es la selección automática)."""
        saved = await self.ctx.store.kv_get(SELECTION_KEY)
        if saved and saved.get("ids") is not None:
            return [i for i in saved["ids"] if i in self.catalog], False
        locs = await self.ctx.store.list_locations()
        radius = (await self.ctx.plugin_settings())["radius_km"]
        return nearby(list(self.catalog.values()), locs, radius)[:MAX_STATIONS], True

    async def on_location_created(self, loc: dict) -> None:
        if (await self.selection())[1]:
            await self.ingest()

    # ------------------------------------------------------------------ ingesta
    async def ingest(self, now: datetime | None = None) -> None:
        ids, _ = await self.selection()
        if not ids:
            return
        pts = points([self.catalog[i] for i in ids])
        now = iso((now or utcnow()).replace(minute=0, second=0, microsecond=0))
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            for k in range(0, len(pts), BATCH_POINTS):
                batch = pts[k:k + BATCH_POINTS]
                params = {
                    "latitude": ",".join(str(st["lat"]) for _, _, st in batch),
                    "longitude": ",".join(str(st["lon"]) for _, _, st in batch),
                    "elevation": ",".join(str(st[level]) for _, level, st in batch),
                    "hourly": ",".join(HOURLY_VARIABLES), "past_days": 3, "forecast_days": 7,
                    "timezone": "GMT", "wind_speed_unit": "ms",
                }
                await self._per_minute.acquire(float(len(batch)))
                resp = await self.ctx.http.get(URL, params=params)
                run.calls += 1
                resp.raise_for_status()
                series = point_series(resp.json())
                if len(series) != len(batch):
                    self.ctx.log.warning("nieve: pedidos %d puntos y llegaron %d", len(batch), len(series))
                by_station: dict[str, dict] = {}
                for (sid, level, _), s in zip(batch, series, strict=False):
                    by_station.setdefault(sid, {})[level] = s
                for sid, levels in by_station.items():
                    summary = station_summary(self.catalog[sid], levels.get("base", {}), levels.get("cima", {}), now)
                    await self.ctx.store.put_snapshot(SOURCE, sid, summary, SNAPSHOT_TTL_S)
                    run.add(IngestResult(read=1, accepted=1))

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        """Estaciones elegidas con nevada fuerte en las próximas 24 h o rachas muy fuertes en la cima."""
        ids, _ = await self.selection()
        out = []
        for sid in ids:
            snap = await self.ctx.store.get_snapshot(SOURCE, sid, allow_expired=True)
            if not snap:
                continue
            s = snap["data"]
            day = (s.get("forecast") or [{}])[0]
            snow, gust = day.get("snowfall_m") or 0, s.get("gust_top") or 0
            level = "orange" if snow >= 0.4 else "yellow" if snow >= 0.2 else None
            title = f"Nevada fuerte en {s['name']}: {snow * 100:.0f} cm en 24 h" if level else None
            if gust >= 25 and level is None:              # 90 km/h en la cima
                level, title = "yellow", f"Viento muy fuerte en la cima de {s['name']}: rachas de {gust * 3.6:.0f} km/h"
            if level:
                out.append(NearbyItem(kind="snow", title=title, level=level, family="montana",
                                      detail=(s.get("quality") or {}).get("label"), lat=s["lat"], lon=s["lon"],
                                      observed_at=s.get("at"), url=s.get("url"), id=f"nieve:{sid}"))
        return out

    # ------------------------------------------------------------------ rutas
    def _read_router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/estaciones", summary="Catálogo de estaciones de esquí y cuáles están elegidas")
        async def stations():
            ids, auto = await self.selection()
            locs = await self.ctx.store.list_locations()
            rows = []
            for st in self.catalog.values():
                dist = min((distance_km(st["lat"], st["lon"], loc["lat"], loc["lon"]) for loc in locs), default=None)
                rows.append({"id": st["id"], "name": st["nombre"], "country": st["pais"], "zone": st["zona"],
                             "base_m": st["base"], "top_m": st["cima"], "url": st.get("url"),
                             "distance_km": None if dist is None else round(dist),
                             "selected": st["id"] in ids})
            radius = (await self.ctx.plugin_settings())["radius_km"]
            return envelope({"automatic": auto, "radius_km": radius, "max": MAX_STATIONS, "zones": ZONES,
                             "stations": rows}, sources=[SOURCE])

        @router.get("/resumen", summary="Nieve en las estaciones elegidas (modelo y calidad estimada)")
        async def summaries(location_id: Annotated[str | None, Query()] = None):
            ids, auto = await self.selection()
            loc = await self.ctx.store.get_location(location_id) if location_id else None
            out = []
            for sid in ids:
                snap = await self.ctx.store.get_snapshot(SOURCE, sid, allow_expired=True)
                row = snap["data"] if snap else {"id": sid, "name": self.catalog[sid]["nombre"], "pending": True}
                if loc:
                    st = self.catalog[sid]
                    row = {**row, "distance_km": round(distance_km(st["lat"], st["lon"], loc["lat"], loc["lon"]))}
                out.append(row)
            if loc:
                out.sort(key=lambda r: r["distance_km"])
            return envelope({"automatic": auto, "stations": out}, sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await self.ctx.freshness([SOURCE], PRODUCT))

        return router

    def _admin_router(self) -> APIRouter:
        router = APIRouter()

        @router.put("/seleccion", summary="Elige las estaciones (ids: null vuelve a las cercanas)")
        async def select(body: Selection):
            if body.ids is not None:
                unknown = [i for i in body.ids if i not in self.catalog]
                if unknown:
                    raise ApiError(400, "INVALID_PARAMETER", f"Estaciones desconocidas: {', '.join(unknown)}")
                if len(body.ids) > MAX_STATIONS:
                    raise ApiError(400, "INVALID_PARAMETER", f"Como mucho {MAX_STATIONS} estaciones")
            await self.ctx.store.kv_set(SELECTION_KEY, {"ids": body.ids})
            try:
                await self.ingest()
            except Exception as exc:  # la selección queda guardada; la tarea programada lo reintentará
                self.ctx.log.warning("nieve: ingesta tras cambiar la selección falló: %s", exc)
            ids, auto = await self.selection()
            return envelope({"automatic": auto, "ids": ids}, sources=[SOURCE])

        return router


def create_plugin() -> Plugin:
    return NievePlugin()


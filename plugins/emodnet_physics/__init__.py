"""Mareógrafos EMODnet: una consulta regional acotada por hora, sin credenciales."""

from datetime import datetime, timedelta

import httpx
from fastapi import APIRouter

from dash_core.sdk import (
    CoreContext,
    LicenseNotice,
    Observation,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    station_key,
    utcnow,
)

from .normalize import BASE, COLUMNS, DATASET, WINDOW_S, normalize, with_age

SOURCE = "emodnet-physics"
PRODUCT = "sea-level"
NOTICE = LicenseNotice(
    source=SOURCE, license="CC-BY-SA (versión no indicada por el proveedor)",
    text="EMODnet Physics y proveedores originales. Normalización de Otea; nivel relativo al datum local.",
    url=f"https://erddap.emodnet-physics.eu/erddap/info/{DATASET}/index.html",
)


def query_url(now: datetime) -> str:
    start = iso(now - timedelta(seconds=WINDOW_S))
    return (BASE + ".json?" + ",".join(COLUMNS)
            + "&latitude>=27&latitude<=44.5&longitude>=-19&longitude<=5"
            + f"&time>={start}&time<={iso(now)}"
            + '&orderByMax(%22SOURCE,PLATFORMCODE,SENSOR,time%22)')


class EmodnetPhysicsPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("sea-level", self.poll, "17 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/estaciones", summary="Nivel del mar medido, fecha y calidad por mareógrafo")
        async def stations():
            state = await self.state()
            warnings = ["Nivel respecto al datum local; no comparar alturas entre estaciones. No apto para navegación."]
            if not state["stations"]:
                warnings.append("La fuente no devuelve mediciones para las últimas 48 horas en esta área.")
            elif any(r["status"] != "fresh" for r in state["stations"]):
                warnings.append("Hay mediciones antiguas: consulta la fecha de cada estación.")
            if state["rejected_rows"]:
                warnings.append(f"Filas descartadas por fecha, posición o formato: {state['rejected_rows']}.")
            return envelope(state, sources=[SOURCE], license_notices=[NOTICE], warnings=warnings,
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        ctx.add_router(router)

    async def state(self, now: datetime | None = None) -> dict:
        snap = await self.ctx.store.get_snapshot(SOURCE, "state", allow_expired=True)
        if snap is None:
            raise SourceUnavailable(SOURCE, "Todavía no hay una consulta completada")
        data = snap["data"]
        now = now or utcnow()
        return {**data, "stations": [with_age(r, now) for r in data["stations"]]}

    async def poll(self, now: datetime | None = None) -> None:
        now = now or utcnow()
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            try:
                run.calls += 1
                response = await self.ctx.http.get(query_url(now))
                # Solo el mensaje específico de consulta vacía es un 404 válido.
                if response.status_code == 404 and "Your query produced no matching results." in response.text:
                    stations, rejected = [], 0
                else:
                    response.raise_for_status()
                    stations, rejected = normalize(response.json(), now)
            except (httpx.HTTPError, ValueError) as exc:
                raise SourceUnavailable(SOURCE, "Fallo de descarga o formato ERDDAP") from exc
            if rejected and not stations:
                raise SourceUnavailable(SOURCE, "Todas las filas recibidas son inválidas")
            rows = [Observation(SOURCE, "measured", station_key(SOURCE, r["id"]), "sea_level",
                                r["observed_at"], r["sea_level_m"], quality=r["quality"])
                    for r in stations if r["sea_level_m"] is not None]
            run.add(await self.ctx.store.upsert_observations(rows))
            await self.ctx.store.put_snapshot(SOURCE, "state", {
                "stations": stations, "fetched_at": iso(now), "dataset": DATASET,
                "window_start": iso(now - timedelta(seconds=WINDOW_S)), "window_end": iso(now),
                "rejected_rows": rejected,
            }, ttl_s=WINDOW_S)


def create_plugin() -> Plugin:
    return EmodnetPhysicsPlugin()

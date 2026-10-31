"""Calidad del aire como capa del mapa: el modelo CAMS que guarda open-meteo, una fila por ubicación.

No lee ninguna fuente: usa `forecast_issues`/`latest_forecast` del Store (modelo `cams`). Es un modelo de calidad del
aire (Copernicus), no una medición; la web y los datos lo dicen. Las mediciones reales (MITECO, EEA, OpenAQ) están
pendientes de licencia o key.
"""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query

from dash_core.sdk import CoreContext, LicenseNotice, Plugin, envelope, iso, utcnow

from .normalize import BANDS, VARIABLES, record

SOURCE = "aire"
NOTICE = LicenseNotice(
    source="cams", license="CC BY 4.0 (Copernicus)",
    text="Contiene datos de Copernicus Atmosphere Monitoring Service (CAMS) modificados, vía Open-Meteo. "
         "Es un modelo, no una medición.",
    url="https://atmosphere.copernicus.eu/")


class AirePlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        router = APIRouter()

        @router.get("/mapa", summary="Calidad del aire (modelo CAMS) de todas las ubicaciones, para el mapa")
        async def mapa(offset_h: Annotated[int, Query(ge=0, le=96, description="Horas desde ahora")] = 0):
            when = utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=offset_h)
            rows = []
            for loc in await ctx.store.list_locations():
                got = await ctx.store.latest_forecast(
                    loc["site_key"], VARIABLES, resolution="hourly", models=["cams"],
                    start=iso(when - timedelta(hours=3)), end=iso(when + timedelta(hours=3)))
                cams = got.get("cams")
                rec = record(loc, cams["series"], when, cams["issued_at"]) if cams else None
                if rec:
                    rows.append(rec)
            legend = [{"max": None if top == float("inf") else top, "label": label, "color": color}
                      for top, label, color in BANDS]
            return envelope({"kind": "model", "model": "CAMS", "valid_for": iso(when), "legend": legend,
                             "locations": rows}, sources=["open-meteo"], license_notices=[NOTICE],
                            total_count=len(rows), freshness=await ctx.freshness(["open-meteo"]))

        ctx.add_router(router)


def create_plugin() -> Plugin:
    return AirePlugin()

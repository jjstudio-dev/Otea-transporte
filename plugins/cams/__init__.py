"""CAMS Europa (malla de calidad del aire): addon reservado a la espera de la key del Atmosphere Data Store.

Todavía no descarga nada: el conjunto `cams-europe-air-quality-forecasts` del ADS (GRIB/NetCDF por la API de
cdsapi) no se ha podido verificar sin una cuenta, y el proyecto no escribe conectores sin comprobar el formato real.
Cuando exista la key: pedirla en https://ads.atmosphere.copernicus.eu/how-to-api, guardarla como `ads_api_key` y
cargar una fixture real. Lo único que hace hoy es contar su estado.
"""

from fastapi import APIRouter

from dash_core.sdk import CoreContext, Plugin, envelope

SOURCE = "cams"
DATASET = "cams-europe-air-quality-forecasts"


class CamsPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        router = APIRouter()

        @router.get("/estado", summary="Estado del addon CAMS Europa (pendiente de key y de verificar la descarga)")
        async def estado():
            return envelope({"status": "prepared", "downloads": False, "dataset": DATASET,
                             "needs": "ads_api_key (gratuita, Atmosphere Data Store)",
                             "meanwhile": "El addon `aire` da la capa del mapa con el modelo CAMS (Open-Meteo)"},
                            sources=[SOURCE])

        ctx.add_router(router)


def create_plugin() -> Plugin:
    return CamsPlugin()

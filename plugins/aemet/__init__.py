"""AEMET OpenData: observación real de ~900 estaciones españolas (patrón de dos pasos: la API devuelve
una URL temporal 'datos' que hay que descargar después). Requiere la key gratuita 'aemet_api_key'."""

import json

from fastapi import APIRouter

from dash_core.sdk import CoreContext, LicenseNotice, Plugin, envelope

from .normalize import SOURCE, normalize_observations

BASE = "https://opendata.aemet.es/opendata/api"
RENEW_URL = "https://opendata.aemet.es/centrodedescargas/altaUsuario"
NOTICE = LicenseNotice(source=SOURCE, license="AEMET aviso legal", text="Fuente: AEMET", url="https://www.aemet.es/")


class AemetPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("observations", self.ingest_observations, "25,55 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/stations", summary="Estaciones AEMET con su última observación (GeoJSON)")
        async def stations():
            snap = await ctx.store.get_snapshot(SOURCE, "stations", allow_expired=True)
            items = list((snap or {}).get("data", {}).values())
            features = [{"type": "Feature", "id": s["id"], "properties": s,
                         "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]}}
                        for s in items if s.get("lat") is not None]
            return {"type": "FeatureCollection", "features": features,
                    "meta": envelope(None, sources=[SOURCE], license_notices=[NOTICE],
                                     total_count=len(features))["meta"]}

        ctx.add_router(router)

    async def _two_step(self, path: str, run) -> list:
        key = self.ctx.secrets.get("aemet_api_key")
        if not key:
            raise LookupError("falta el secreto aemet_api_key")
        first = await self.ctx.http.get(f"{BASE}/{path}", headers={"api_key": key, "cache-control": "no-cache"})
        run.calls += 1
        if first.status_code == 401:     # caducada o retirada (las keys sin fecha se retiran desde el 15-10-2026)
            raise PermissionError(f"AEMET rechaza la API key: pide una nueva en {RENEW_URL} "
                                  "y guárdala en secrets/aemet_api_key")
        first.raise_for_status()
        meta = first.json()
        if meta.get("estado") != 200 or "datos" not in meta:
            raise RuntimeError(f"AEMET: {meta.get('descripcion', 'respuesta inesperada')}")
        second = await self.ctx.http.get(meta["datos"])
        run.calls += 1
        second.raise_for_status()
        # AEMET sirve 'datos' en ISO-8859-15 aunque a veces no lo declara
        text = second.content.decode(second.encoding or "iso-8859-15", errors="replace")
        return json.loads(text)

    async def ingest_observations(self) -> None:
        async with self.ctx.ingest(SOURCE, "observacion_convencional") as run:
            rows = await self._two_step("observacion/convencional/todas", run)
            obs, stations = normalize_observations(rows)
            run.add(await self.ctx.store.upsert_observations(obs))
            await self.ctx.store.put_snapshot(SOURCE, "stations", stations, 6 * 3600)


def create_plugin() -> Plugin:
    return AemetPlugin()

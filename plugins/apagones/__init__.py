"""Apagones: caída brusca de la demanda eléctrica peninsular (REE) y cortes de Internet por provincia (IODA).

- Luz: usa las series del addon ree (demanda real y prevista cada 5 min). Si la real cae un 15 % o más por debajo de
  la prevista para esa hora, es la huella de un apagón (el 28-04-2025 cayó más del 50 %). Sin red propia.
- Internet: IODA (Georgia Tech, sin key, verificado el 21-10-2026), cortes detectados por provincia en España en las
  últimas 6 horas, cada 15 minutos. Es una detección automática: puede haber falsos positivos.
"""

from datetime import timedelta

from fastapi import APIRouter

from dash_core.sdk import CoreContext, IngestResult, LicenseNotice, NearbyItem, Plugin, envelope, iso, utcnow

from .normalize import demand_drop, drop_level, ioda_events, matches, ongoing

SOURCE = "apagones"
IODA = "https://api.ioda.inetintel.cc.gatech.edu/v2/outages/events"
PENINSULA = (-9.6, 35.9, 3.4, 43.9)
NOTICES = [LicenseNotice(source="ioda", license="CC BY-NC 4.0 (IODA, Georgia Tech)",
                         text="Internet Outage Detection and Analysis", url="https://ioda.inetintel.cc.gatech.edu/"),
           LicenseNotice(source="ree", license="Uso libre con atribución", text="Red Eléctrica (REData)",
                         url="https://www.ree.es/es/datos/apidatos")]


class ApagonesPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("internet", self.ingest_ioda, "*/15 * * * *", run_on_start=True)
        ctx.provide("nearby", self.nearby)
        router = APIRouter()

        @router.get("/estado", summary="Demanda eléctrica frente a la prevista y cortes de Internet en curso")
        async def status():
            return envelope(await self.status(), sources=[SOURCE, "ree"], license_notices=NOTICES)

        ctx.add_router(router)

    async def ingest_ioda(self) -> None:
        now = utcnow()
        async with self.ctx.ingest(SOURCE, "internet") as run:
            resp = await self.ctx.http.get(IODA, params={
                "from": int((now - timedelta(hours=6)).timestamp()), "until": int(now.timestamp()),
                "entityType": "region", "relatedTo": "country/ES", "limit": 200})
            run.calls += 1
            resp.raise_for_status()
            evs = ioda_events(resp.json())
            await self.ctx.store.put_snapshot(SOURCE, "ioda", evs, 3600)
            run.add(IngestResult(read=len(evs), accepted=len(evs)))

    async def _drop(self) -> dict | None:
        since = iso(utcnow() - timedelta(hours=3))
        obs = await self.ctx.store.scalar_series("ree.demand", region="es-peninsula", start=since, kind="observed")
        fc = await self.ctx.store.scalar_series("ree.demand", region="es-peninsula", start=since, kind="forecast")
        return demand_drop(obs, fc)

    async def status(self) -> dict:
        evs = (await self.ctx.store.get_snapshot(SOURCE, "ioda", allow_expired=True) or {}).get("data") or []
        return {"electricity": await self._drop(), "internet_ongoing": ongoing(evs, utcnow()), "internet_6h": evs}

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        out = []
        drop = await self._drop()
        lv = drop_level(drop)
        evs = ongoing((await self.ctx.store.get_snapshot(SOURCE, "ioda", allow_expired=True) or {}).get("data") or [],
                      utcnow())
        w, s, e, n = PENINSULA
        for loc in locations:
            if lv and w <= loc["lon"] <= e and s <= loc["lat"] <= n:
                out.append(NearbyItem(kind="blackout", title="Caída brusca de la demanda eléctrica: posible apagón",
                                      level=lv, family="energia",
                                      detail=f"{drop['drop'] * 100:.0f} % por debajo de la prevista de REE",
                                      location_id=loc["id"], observed_at=drop["at"], id=f"apagones:luz:{loc['id']}"))
            for ev in evs:
                if matches(ev["region"], loc):
                    out.append(NearbyItem(kind="internet_outage", level="yellow", family="energia",
                                          title=f"Corte de Internet detectado en {ev['region']}",
                                          detail=f"Detección automática de IODA ({ev['source']}) desde {ev['start']}",
                                          location_id=loc["id"], observed_at=ev["start"],
                                          url="https://ioda.inetintel.cc.gatech.edu/country/ES",
                                          id=f"apagones:internet:{loc['id']}:{ev['code']}"))
        return out


def create_plugin() -> Plugin:
    return ApagonesPlugin()

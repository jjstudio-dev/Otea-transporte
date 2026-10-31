"""Carreteras: cortes, inundaciones, desprendimientos y accidentes en las carreteras de España (DGT).

Fuente: DATEX II v3 del Punto de Acceso Nacional de la DGT (nap.dgt.es, sin key, verificada el 21-10-2026), ~3,5 MB
cada 10 minutos. Las incidencias se guardan como eventos `road_incident` con coordenadas (mapa y Riesgos), y las de
cerca de cada ubicación salen en «Lo importante cerca»: naranja si la carretera se corta por inundación u otra causa
natural, amarillo para el resto de cortes, accidentes y desprendimientos. Las obras que solo cierran carriles se
descartan. No incluye País Vasco ni Cataluña (tienen su propio servicio de tráfico).
"""

from dash_core.sdk import CoreContext, NearbyItem, Plugin, iso, utcnow

from .normalize import events, level, parse

SOURCE = "carreteras"
URL = "https://nap.dgt.es/datex2/v3/dgt/SituationPublication/datex2_v36.xml"


class CarreterasPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("incidencias", self.ingest, "*/10 * * * *", run_on_start=True)
        ctx.provide("nearby", self.nearby)

    async def ingest(self) -> None:
        async with self.ctx.ingest(SOURCE, "incidencias") as run:
            resp = await self.ctx.http.get(URL)
            run.calls += 1
            resp.raise_for_status()
            incidents = parse(resp.content)
            run.add(await self.ctx.store.upsert_events(events(incidents, SOURCE)))
            await self.ctx.store.put_snapshot(SOURCE, "active", [i["id"] for i in incidents], 3600)

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        radius = (await self.ctx.plugin_settings())["radius_km"]
        active = set((await self.ctx.store.get_snapshot(SOURCE, "active") or {}).get("data") or [])
        out = []
        for loc in locations:
            rows = await self.ctx.store.query_events(sources=[SOURCE], near=(loc["lat"], loc["lon"], radius), limit=200)
            for ev in rows:
                if ev["external_id"] not in active:
                    continue                                    # ya no figura en la publicación: resuelta
                p = ev.get("properties") or {}
                lv = level({**p, "kind": p.get("kind"), "natural": p.get("natural")})
                if not lv:
                    continue
                town = ", ".join(x for x in (p.get("municipality"), p.get("province")) if x)
                out.append(NearbyItem(kind="road", title=ev["title"], level=lv, family="trafico",
                                      detail=town or None, lat=ev["lat"], lon=ev["lon"], location_id=loc["id"],
                                      observed_at=ev["started_at"] or iso(utcnow()), url=ev.get("url"),
                                      id=f"event:{SOURCE}:{ev['external_id']}"))
        return out


def create_plugin() -> Plugin:
    return CarreterasPlugin()

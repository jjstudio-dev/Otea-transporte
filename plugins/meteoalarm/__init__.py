"""Meteoalarm: avisos meteorológicos oficiales de Europa (en España, los de AEMET) como avisos CAP.

API pública sin key (feeds.meteoalarm.org, verificada el 2026-10-20). `warnings/feeds-<país>` devuelve el
conjunto completo de avisos del país en CAP-JSON (2,6 MB en España): por eso se consulta cada hora y los
avisos vigentes que desaparecen del feed se marcan como sustituidos. El JSON no trae polígonos, solo
zonas EMMA_ID; el CAP-XML de cada aviso tampoco en el caso de AEMET.
"""

from dash_core.sdk import CoreContext, NearbyItem, Plugin, alert_from_cap, iso, utcnow

from .zones import zone_of, zones

SOURCE = "meteoalarm"
FEED = "https://feeds.meteoalarm.org/api/v1/warnings/feeds-{country}"
COUNTRIES = ("spain",)        # p. ej. añade "portugal" o "andorra" (cada país es un feed completo)


def normalize(payload: dict, source: str = SOURCE) -> tuple[list, int]:
    """CAP-JSON de Meteoalarm → (avisos, leídos). Un aviso mal formado se descarta sin parar el resto."""
    items = payload.get("warnings") or []
    alerts = []
    for w in items:
        try:
            alert = alert_from_cap(w.get("alert") or {}, source)
        except (KeyError, TypeError, ValueError):
            continue
        alert.properties["meteoalarm_uuid"] = w.get("uuid")
        alerts.append(alert)
    return alerts, len(items)


class MeteoalarmPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("warnings", self.fetch, "4 * * * *", run_on_start=True)   # sin rutas: /v1/alerts
        ctx.provide("nearby", self.nearby)

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        """Avisos vigentes de la zona EMMA donde cae cada ubicación (el aviso es de zona: sin distancia)."""
        out = []
        now = iso(utcnow())
        for loc in locations:
            code = zone_of(loc["lat"], loc["lon"])
            if code is None:
                continue
            for a in await self.ctx.store.query_alerts(active_at=now, sources=[SOURCE], geocode=code):
                if a.get("level") not in ("yellow", "orange", "red"):
                    continue
                out.append(NearbyItem(
                    kind="alert", title=f"{a.get('event') or 'Aviso'} — {zones()[code]['name']}", level=a["level"],
                    family="riesgos", detail=a.get("headline"), location_id=loc["id"],
                    observed_at=a.get("onset") or a.get("sent"), expires=a.get("expires"), url=a.get("web"),
                    id=f"meteoalarm:{a['external_id']}:{loc['id']}", extra={"zone": code, "hazard": a.get("hazard")}))
        return out

    async def fetch(self) -> None:
        async with self.ctx.ingest(SOURCE, "warnings") as run:
            alerts, read = [], 0
            for country in COUNTRIES:
                resp = await self.ctx.http.get(FEED.format(country=country))
                run.calls += 1
                resp.raise_for_status()
                found, n = normalize(resp.json())
                alerts += found
                read += n
            result = await self.ctx.store.upsert_alerts(alerts)
            result.read, result.rejected = read, read - len(alerts)
            # Cada feed es completo: lo vigente que ya no aparece en ninguno se ha retirado o sustituido
            await self.ctx.store.supersede_alerts(SOURCE, [a.external_id for a in alerts])
            run.add(result)


def create_plugin() -> Plugin:
    return MeteoalarmPlugin()

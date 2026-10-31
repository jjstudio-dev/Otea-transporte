"""Copernicus EMS Rapid Mapping: activaciones de cartografía de emergencia (inundaciones, incendios, sismos…).

API pública del panel de Rapid Mapping (sin key), verificada el 2026-10-20: `public-activations-info`
devuelve las activaciones más recientes primero, con el centroide en WKT. Cada activación es un evento
con su categoría, países y estado (cerrada o activa). Datos © Unión Europea, Copernicus EMS.
"""

import re

from dash_core.sdk import CoreContext, Event, Plugin, norm_iso

SOURCE = "cems-rapid"
URL = "https://rapidmapping.emergency.copernicus.eu/backend/dashboard-api/public-activations-info/"
VIEWER = "https://rapidmapping.emergency.copernicus.eu/{code}"
POINT = re.compile(r"POINT\s*\(\s*(-?[\d.]+)\s+(-?[\d.]+)\s*\)", re.IGNORECASE)
TYPES = {"flood": "flood", "wildfire": "fire", "earthquake": "earthquake", "storm": "storm",
         "volcanic activity": "volcano", "landslide": "landslide", "tsunami": "tsunami"}


def normalize(payload: dict) -> tuple[list[Event], int]:
    """Normalización pura: (eventos, leídos). Sin código o fecha, la activación se descarta."""
    items = payload.get("results") or []
    events = []
    for a in items:
        if not a.get("code") or not a.get("eventTime"):
            continue
        m = POINT.match(a.get("centroid") or "")
        closed = bool(a.get("closed"))
        events.append(Event(
            SOURCE, a["code"], TYPES.get(str(a.get("category", "")).lower(), "disaster"), norm_iso(a["eventTime"]),
            lat=float(m.group(2)) if m else None, lon=float(m.group(1)) if m else None,
            title=f"{a['code']} · {a.get('name') or a.get('category')}",
            updated_at=norm_iso(a["lastUpdate"]) if a.get("lastUpdate") else None,
            ended_at=norm_iso(a["lastUpdate"]) if closed and a.get("lastUpdate") else None,
            url=VIEWER.format(code=a["code"]),
            properties={k: v for k, v in {
                "category": a.get("category"), "countries": a.get("countries") or [],
                "activated_at": norm_iso(a["activationTime"]) if a.get("activationTime") else None,
                "closed": closed, "aois": a.get("n_aois"), "products": a.get("n_products"),
                "gdacs_id": a.get("gdacsId")}.items() if v is not None}))
    return events, len(items)


class CemsRapidPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("activations", self.poll, "13 * * * *", run_on_start=True)

    async def poll(self) -> None:
        async with self.ctx.ingest(SOURCE, "activations") as run:
            resp = await self.ctx.http.get(URL, params={"limit": 50})
            run.calls += 1
            resp.raise_for_status()
            events, read = normalize(resp.json())
            result = await self.ctx.store.upsert_events(events)
            result.read = read
            run.add(result)


def create_plugin() -> Plugin:
    return CemsRapidPlugin()

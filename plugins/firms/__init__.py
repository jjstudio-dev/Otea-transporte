"""Incendios: focos de calor VIIRS de NASA FIRMS para NOAA-20 y NOAA-21.

Usa los ficheros públicos de 24 h por región (no necesitan MAP_KEY). S-NPP queda fuera porque su NRT
deja de distribuirse el 01-11-2026. Europa no incluye Canarias, que está en el fichero de África.
Cada detección se guarda como evento `fire` (idempotente: el mismo foco no se duplica entre descargas).
"""

from dash_core.sdk import CoreContext, Plugin

from .normalize import normalize_active_fires

SOURCE = "firms"
BASE = "https://firms.modaps.eosdis.nasa.gov/data/active_fire"
FEEDS = {
    # producto: (ruta del fichero, cron)
    "noaa20_europe": ("noaa-20-viirs-c2/csv/J1_VIIRS_C2_Europe_24h.csv", "7,37 * * * *"),
    "noaa21_europe": ("noaa-21-viirs-c2/csv/J2_VIIRS_C2_Europe_24h.csv", "12,42 * * * *"),
    # ~1 MB cada uno: solo cada 3 h (Canarias)
    "noaa20_africa": ("noaa-20-viirs-c2/csv/J1_VIIRS_C2_Northern_and_Central_Africa_24h.csv", "17 */3 * * *"),
    "noaa21_africa": ("noaa-21-viirs-c2/csv/J2_VIIRS_C2_Northern_and_Central_Africa_24h.csv", "22 */3 * * *"),
}


class FirmsPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        for product, (path, cron) in FEEDS.items():
            ctx.add_task(product, self._task(product, path), cron, run_on_start=product.endswith("europe"))

    def _task(self, product: str, path: str):
        async def run() -> None:
            await self.fetch(product, path)
        return run

    async def fetch(self, product: str, path: str) -> None:
        async with self.ctx.ingest(SOURCE, product) as run:
            resp = await self.ctx.http.get(f"{BASE}/{path}")
            run.calls += 1
            resp.raise_for_status()
            events, read = normalize_active_fires(resp.text, SOURCE)
            result = await self.ctx.store.upsert_events(events)
            result.read = read
            run.add(result)


def create_plugin() -> Plugin:
    return FirmsPlugin()

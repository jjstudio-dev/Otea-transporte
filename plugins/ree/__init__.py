"""Red Eléctrica (REData): precios PVPC y spot, demanda peninsular en tiempo real y cuota renovable.

API pública sin key (apidatos.ree.es). Las fechas de consulta son locales de Madrid. A veces responde 400
"Los datos solicitados no están disponibles en este momento": la ingesta falla con ese motivo y se
reintenta en la siguiente ejecución. Reutilización con atribución a Red Eléctrica.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from dash_core.sdk import CoreContext, Plugin

from .normalize import DEMAND, PRICES, error_detail, renewable_share, series_points

SOURCE = "ree"
BASE = "https://apidatos.ree.es/es/datos"
MADRID = ZoneInfo("Europe/Madrid")


def _window(days_back: int, days_ahead: int, now: datetime | None = None) -> dict:
    today = (now or datetime.now(MADRID)).astimezone(MADRID).date()
    start, end = today - timedelta(days=days_back), today + timedelta(days=days_ahead)
    return {"start_date": f"{start.isoformat()}T00:00", "end_date": f"{end.isoformat()}T23:59"}


class ReePlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("prices", self.prices, "5 * * * *", run_on_start=True)       # PVPC de mañana: ~20:30
        ctx.add_task("demand", self.demand, "*/10 * * * *", run_on_start=True)
        ctx.add_task("balance", self.balance, "40 6 * * *", run_on_start=True)

    async def _get(self, path: str, params: dict, run) -> dict:
        resp = await self.ctx.http.get(f"{BASE}/{path}", params=params)
        run.calls += 1
        data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code >= 400:
            # El motivo queda en ingest_runs.error (p. ej. "datos no disponibles en este momento")
            raise RuntimeError(f"REE {resp.status_code}: {error_detail(data) or path}")
        return data

    async def prices(self) -> None:
        async with self.ctx.ingest(SOURCE, "prices") as run:
            data = await self._get("mercados/precios-mercados-tiempo-real", {**_window(1, 1), "time_trunc": "hour"},
                                   run)
            run.add(await self.ctx.store.upsert_series(series_points(data, PRICES)))

    async def demand(self) -> None:
        async with self.ctx.ingest(SOURCE, "demand") as run:
            data = await self._get("demanda/demanda-tiempo-real", {**_window(0, 0), "time_trunc": "hour"}, run)
            run.add(await self.ctx.store.upsert_series(series_points(data, DEMAND)))

    async def balance(self) -> None:
        async with self.ctx.ingest(SOURCE, "balance") as run:
            data = await self._get("balance/balance-electrico", {**_window(7, 0), "time_trunc": "day"}, run)
            run.add(await self.ctx.store.upsert_series(renewable_share(data)))


def create_plugin() -> Plugin:
    return ReePlugin()

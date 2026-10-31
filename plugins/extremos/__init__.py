"""Extremos: calor y frío anómalos para cada ubicación, frente a su propia climatología (sin red).

Usa lo que ya guarda el dash: el reanálisis ERA5 diario de 1991-2020 (plugin open-meteo, relleno desde 1940)
para los percentiles de cada fecha, y la previsión diaria del mejor modelo para los próximos 7 días. Así «calor
anómalo» significa lo mismo en Burgos que en Sevilla. Los episodios salen en «Lo importante cerca» y en el
widget; son un cálculo propio: los avisos oficiales de temperaturas son los de AEMET (plugin meteoalarm).
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter

from dash_core.sdk import ApiError, CoreContext, NearbyItem, Plugin, envelope, iso, utcnow

from .normalize import climatology, episodes, next_days, title

SOURCE = "extremos"
DAYS = 7
CLIMA_TTL_S = 7 * 86400


class ExtremosPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.provide("nearby", self.nearby)
        router = APIRouter()

        @router.get("/{location_id}", summary="Próximos días frente a lo normal y episodios de calor o frío")
        async def outlook(location_id: str):
            loc = await ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            return envelope(await self.outlook(loc), sources=[SOURCE, "open-meteo"])

        ctx.add_router(router)

    async def _climate(self, loc: dict, days: list) -> dict:
        """Percentiles por fecha (se guardan una semana: la normal no cambia)."""
        key = f"clima:{loc['site_key']}:{days[0].isoformat()}"
        snap = await self.ctx.store.get_snapshot(SOURCE, key)
        if snap:
            return snap["data"]
        out = {}
        for var in ("temperature_2m_max", "temperature_2m_min"):
            rows = await self.ctx.store.series(loc["site_key"], var, start="1991-01-01T00:00:00Z",
                                               end="2020-12-31T23:59:59Z", kind="reanalysis")
            out[var] = climatology([[r["t"], r["v"]] for r in rows], days)
        if any(out["temperature_2m_max"].values()):        # sin ERA5 todavía: no se guarda (se reintenta)
            await self.ctx.store.put_snapshot(SOURCE, key, out, CLIMA_TTL_S)
        return out

    async def outlook(self, loc: dict, now: datetime | None = None) -> dict:
        now = now or utcnow()
        today = now.astimezone(ZoneInfo(loc.get("timezone") or "UTC")).date()
        days = next_days(today, DAYS)
        clima = await self._climate(loc, days)
        fc = (await self.ctx.store.latest_forecast(loc["site_key"], ["temperature_2m_max", "temperature_2m_min"],
                                                   resolution="daily", models=["best_match"],
                                                   start=iso(now - timedelta(days=1)),
                                                   end=iso(now + timedelta(days=DAYS + 1)))).get("best_match") or {}
        s = fc.get("series", {})
        rows = []
        for d in days:
            k = d.isoformat()
            hi = next((v for t, v in s.get("temperature_2m_max", []) if t.startswith(k)), None)
            lo = next((v for t, v in s.get("temperature_2m_min", []) if t.startswith(k)), None)
            cmax, cmin = clima["temperature_2m_max"].get(k, {}), clima["temperature_2m_min"].get(k, {})
            rows.append({"date": k, "max": hi, "min": lo, "p95_max": cmax.get("p95"), "p99_max": cmax.get("p99"),
                         "p5_min": cmin.get("p5"), "p10_min": cmin.get("p10")})
        has_clima = any(r["p95_max"] is not None for r in rows)
        has_fc = any(r["max"] is not None for r in rows)
        status = "ok" if has_clima and has_fc else "no_climate" if not has_clima else "no_forecast"
        return {"status": status, "location_id": loc["id"], "days": rows,
                "episodes": episodes(rows) if status == "ok" else []}

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        out = []
        for loc in locations:
            o = await self.outlook(loc)
            for ep in o["episodes"]:
                day = lambda iso: f"{int(iso[8:])} {MONTHS[int(iso[5:7]) - 1]}"  # noqa: E731
                when = (f"el {day(ep['start'])}" if ep["start"] == ep["end"]
                        else f"del {day(ep['start'])} al {day(ep['end'])}")
                out.append(NearbyItem(kind=ep["kind"], title=f"{title(ep)} en {loc['name']}", level=ep["level"],
                                      family="tiempo",
                                      detail=(f"Previsión del modelo para {when}, no un aviso oficial. "
                                              "Se compara con el clima de 1991-2020 de aquí."),
                                      extra={"forecast": True}, location_id=loc["id"], lat=loc["lat"], lon=loc["lon"],
                                      observed_at=f"{ep['start']}T12:00:00Z",
                                      id=f"extremos:{loc['id']}:{ep['kind']}:{ep['start']}"))
        return out


MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def create_plugin() -> Plugin:
    return ExtremosPlugin()

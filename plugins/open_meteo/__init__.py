"""Open-Meteo: tiempo actual, previsión multi-modelo (todas las emisiones), aire/polen, histórico ERA5
desde 1940 y geocodificación. Uso personal no comercial (API gratuita, <10.000 llamadas/día)."""

import asyncio
from datetime import date, timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, Query

from dash_core.sdk import (
    CoreContext,
    Freshness,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    WeightedRateLimiter,
    envelope,
    iso,
    utcnow,
)

from .normalize import (
    AIR_VARIABLES,
    ARCHIVE_DAILY_VARIABLES,
    ARCHIVE_HOURLY_VARIABLES,
    CURRENT_VARIABLES,
    DAILY_FORECAST_VARIABLES,
    FLOOD_VARIABLES,
    FORECAST_MODELS,
    HOURLY_VARIABLES,
    archive_observations,
    current_observations,
    forecast_records,
    geocode_results,
    normalize_current,
)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"
SOURCE = "open-meteo"
NOTICE = LicenseNotice(source=SOURCE, license="CC-BY-4.0", text="Weather data by Open-Meteo.com",
                       url="https://open-meteo.com/")
ARCHIVE_START = date(1940, 1, 1)
ERA5_LAG_DAYS = 6


def call_weight(params: dict) -> float:
    """Peso según Open-Meteo: >14 días o >10 variables cuentan como varias llamadas."""
    if "start_date" in params and "end_date" in params:
        days = (date.fromisoformat(params["end_date"]) - date.fromisoformat(params["start_date"])).days + 1
    else:
        days = int(params.get("forecast_days", 7)) + int(params.get("past_days", 0))
    nvars = sum(len(str(params[k]).split(",")) for k in ("hourly", "daily", "current") if k in params)
    return max(1.0, days / 14) * max(1.0, nvars / 10)


def enriched_timezone(current: str | None, raw: dict) -> str:
    """La zona horaria que dio el usuario o el geocodificador se respeta; solo se rellena si falta o es UTC."""
    if current and current not in ("UTC", "GMT"):
        return current
    return raw.get("timezone") or "UTC"


class OpenMeteoPlugin(Plugin):
    BLOCK_PAUSE_S = 1.0     # pausa entre bloques de 10 años del relleno histórico
    RETRY_WAIT_S = 61.0     # espera tras "Minutely API request limit exceeded"
    RETRY_5XX_S = 15.0      # espera base ante errores 5xx transitorios
    INTERACTIVE_RESERVE = 0.10
    INTERACTIVE_WAIT_S = 10.0  # una petición del usuario no espera más: 503 controlado

    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        # Límite oficial: 600/min, 5.000/h, 10.000/día (ponderadas). Presupuesto al 80 %, con un 10 %
        # reservado para lo interactivo (geocode, /current): el relleno histórico no lo bloquea
        self._per_minute = WeightedRateLimiter(480, 60, reserve=self.INTERACTIVE_RESERVE)
        self._per_hour = WeightedRateLimiter(4000, 3600, reserve=self.INTERACTIVE_RESERVE)
        self._unavailable: dict[tuple[str, str], float] = {}  # (sitio, modelo) sin cobertura -> hasta cuándo
        ctx.add_router(self._router())
        # El cron marca el ritmo más rápido; los ajustes *_every_min deciden si toca de verdad
        ctx.add_task("current", self.ingest_current, "*/15 * * * *", run_on_start=True)
        ctx.add_task("forecast", self.ingest_forecasts, "7 * * * *", run_on_start=True)
        ctx.add_task("air_quality", self.ingest_air, "17 * * * *", run_on_start=True)
        ctx.add_task("backfill", self.backfill_all, "40 * * * *", run_on_start=True)
        ctx.add_task("flood", self.ingest_flood, "50 5 * * *", run_on_start=True)        # GloFAS: diario
        ctx.provide("geocode", self.geocode)
        ctx.subscribe("location.created", self.on_location_created)

    # ------------------------------------------------------------------ utilidades
    async def _get(self, url: str, params: dict, run=None, *, interactive: bool = False) -> dict:
        weight = call_weight(params)
        wait = self.INTERACTIVE_WAIT_S if interactive else None
        for attempt in range(3):
            await self._per_hour.acquire(weight, priority=interactive, max_wait=wait)
            await self._per_minute.acquire(weight, priority=interactive, max_wait=wait)
            resp = await self.ctx.http.get(url, params=params)
            if run is not None:
                run.calls += 1
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            reason = str(data.get("reason", ""))
            if (resp.status_code == 429 or "limit exceeded" in reason.lower()) and attempt < 2 and not interactive:
                self.ctx.log.warning("límite de Open-Meteo alcanzado; reintento en %.0f s", self.RETRY_WAIT_S)
                await asyncio.sleep(self.RETRY_WAIT_S)
                continue
            if resp.status_code >= 500 and attempt < 2 and not interactive:  # p. ej. "service is overloaded"
                wait = self.RETRY_5XX_S * (attempt + 1)
                self.ctx.log.warning("Open-Meteo %s (%s); reintento en %.0f s", resp.status_code, reason, wait)
                await asyncio.sleep(wait)
                continue
            if resp.status_code >= 400 or data.get("error"):
                raise httpx.HTTPStatusError(reason or f"HTTP {resp.status_code}", request=resp.request, response=resp)
            return data
        raise httpx.HTTPError("Open-Meteo: límite de peticiones persistente")

    @staticmethod
    def _coords(loc: dict) -> dict:
        return {"latitude": round(loc["lat"], 4), "longitude": round(loc["lon"], 4), "timezone": "GMT",
                "wind_speed_unit": "ms"}

    async def _locations(self) -> list[dict]:
        return await self.ctx.store.list_locations()

    async def _due(self, task: str, setting: str) -> bool:
        """¿Toca ya? Guarda en kv cuándo corrió por última vez: vale entre reinicios y entre ejecuciones sueltas
        (la edición Pages lanza cada tarea en un proceso nuevo). Margen de 2 min para el retraso del cron."""
        every_s = int((await self.ctx.plugin_settings())[setting]) * 60
        key = f"{SOURCE}:last-run:{task}"
        last = await self.ctx.store.kv_get(key)
        now = utcnow().timestamp()
        if last is not None and now - float(last) < every_s - 120:
            return False
        await self.ctx.store.kv_set(key, now)
        return True

    async def _models(self) -> list[str]:
        wanted = [m.strip() for m in str((await self.ctx.plugin_settings())["models"] or "").split(",") if m.strip()]
        unknown = [m for m in wanted if m not in FORECAST_MODELS]
        if unknown:
            self.ctx.log.warning("modelos desconocidos en los ajustes, se ignoran: %s", ", ".join(unknown))
        return [m for m in FORECAST_MODELS if m in wanted] or list(FORECAST_MODELS)

    # ------------------------------------------------------------------ tareas
    async def ingest_current(self) -> None:
        locs = await self._locations()
        if not locs or not await self._due("current", "current_every_min"):
            return
        async with self.ctx.ingest(SOURCE, "current") as run:
            for loc in locs:
                raw = await self._get(FORECAST_URL, {**self._coords(loc), "current": ",".join(CURRENT_VARIABLES)}, run)
                run.add(await self.ctx.store.upsert_observations(current_observations(raw, loc["site_key"])))

    async def ingest_forecasts(self, locations: list[dict] | None = None) -> None:
        locs = locations if locations is not None else await self._locations()
        if not locs or (locations is None and not await self._due("forecast", "forecast_every_min")):
            return
        models = await self._models()
        issued = iso(utcnow().replace(minute=0, second=0, microsecond=0))
        async with self.ctx.ingest(SOURCE, "forecast") as run:
            for loc in locs:
                for model in models:
                    key = (loc["site_key"], model)
                    if self._unavailable.get(key, 0) > utcnow().timestamp():
                        continue
                    params = {**self._coords(loc), "models": model, "forecast_days": 10,
                              "hourly": ",".join(HOURLY_VARIABLES), "daily": ",".join(DAILY_FORECAST_VARIABLES)}
                    try:
                        raw = await self._get(FORECAST_URL, params, run)
                    except httpx.HTTPStatusError as exc:
                        if "No data is available" in str(exc):
                            self._unavailable[key] = utcnow().timestamp() + 86400
                            continue
                        raise
                    records = forecast_records(raw, site_key=loc["site_key"], model=model, issued_at=issued)
                    if not records:  # modelo válido pero sin datos en ese punto
                        self._unavailable[key] = utcnow().timestamp() + 86400
                        continue
                    run.add(await self.ctx.store.upsert_forecast_issue(records))

    async def ingest_air(self) -> None:
        locs = await self._locations()
        if not locs or not await self._due("air_quality", "air_every_min"):
            return
        issued = iso(utcnow().replace(minute=0, second=0, microsecond=0))
        async with self.ctx.ingest(SOURCE, "air_quality") as run:
            for loc in locs:
                params = {"latitude": round(loc["lat"], 4), "longitude": round(loc["lon"], 4), "timezone": "GMT",
                          "hourly": ",".join(AIR_VARIABLES), "forecast_days": 5, "past_days": 1}
                raw = await self._get(AIR_URL, params, run)
                records = forecast_records(raw, site_key=loc["site_key"], model="cams", issued_at=issued)
                run.add(await self.ctx.store.upsert_forecast_issue(records))

    async def _ingest_model(self, product: str, url: str, model: str, extra: dict) -> None:
        """Ríos: una emisión por ubicación; sin datos (sin río cerca) se salta 7 días."""
        locs = await self._locations()
        if not locs:
            return
        issued = iso(utcnow().replace(minute=0, second=0, microsecond=0))
        async with self.ctx.ingest(SOURCE, product) as run:
            for loc in locs:
                key = (loc["site_key"], model)
                if self._unavailable.get(key, 0) > utcnow().timestamp():
                    continue
                params = {"latitude": round(loc["lat"], 4), "longitude": round(loc["lon"], 4), "timezone": "GMT",
                          **extra}
                records = forecast_records(await self._get(url, params, run), site_key=loc["site_key"],
                                           model=model, issued_at=issued)
                if not records:
                    self._unavailable[key] = utcnow().timestamp() + 7 * 86400
                    continue
                run.add(await self.ctx.store.upsert_forecast_issue(records))

    async def ingest_flood(self) -> None:
        await self._ingest_model("flood", FLOOD_URL, "glofas",
                                 {"daily": ",".join(FLOOD_VARIABLES), "past_days": 3, "forecast_days": 30})

    async def _spend(self, weight: float) -> bool:
        """Cuenta el gasto del histórico en el día UTC. False si no cabe en `backfill_daily_budget` (0: sin límite)."""
        budget = int((await self.ctx.plugin_settings())["backfill_daily_budget"])
        if budget <= 0:
            return True
        key, today = f"{SOURCE}:backfill-spent", utcnow().date().isoformat()
        spent = await self.ctx.store.kv_get(key) or {}
        used = float(spent.get("weight", 0)) if spent.get("day") == today else 0.0
        if used + weight > budget:
            return False
        await self.ctx.store.kv_set(key, {"day": today, "weight": round(used + weight, 2)})
        return True

    async def backfill_location(self, loc: dict) -> bool:
        """ERA5 diario desde 1940 y horario del último año; reanuda donde lo dejó (kv).
        Devuelve False si paró por el presupuesto diario (sigue en la próxima ejecución)."""
        store = self.ctx.store
        key = f"open-meteo:backfill:{loc['site_key']}"
        state = await store.kv_get(key) or {}
        end = date.today() - timedelta(days=ERA5_LAG_DAYS)
        async with self.ctx.ingest(SOURCE, "archive", trigger="backfill") as run:
            daily_from = date.fromisoformat(state["daily_until"]) + timedelta(days=1) if "daily_until" in state \
                else ARCHIVE_START
            # Bloques de 10 años (~260 llamadas ponderadas cada uno): respuestas acotadas y avance reanudable
            while daily_from <= end:
                block_end = min(date(daily_from.year + 9, 12, 31), end)
                params = {**self._coords(loc), "start_date": daily_from.isoformat(), "end_date": block_end.isoformat(),
                          "daily": ",".join(ARCHIVE_DAILY_VARIABLES)}
                if not await self._spend(call_weight(params)):
                    return False
                raw = await self._get(ARCHIVE_URL, params, run)
                if "timezone" in raw and not state.get("enriched"):
                    await store.update_location(loc["id"], elevation_m=raw.get("elevation"))
                run.add(await store.upsert_observations(archive_observations(raw, site_key=loc["site_key"])))
                state["daily_until"] = block_end.isoformat()
                await store.kv_set(key, state)
                daily_from = block_end + timedelta(days=1)
                await asyncio.sleep(self.BLOCK_PAUSE_S)  # amable con la cuota
            hourly_from = date.fromisoformat(state["hourly_until"]) + timedelta(days=1) if "hourly_until" in state \
                else end - timedelta(days=365)
            if hourly_from <= end:
                params = {**self._coords(loc), "start_date": hourly_from.isoformat(), "end_date": end.isoformat(),
                          "hourly": ",".join(ARCHIVE_HOURLY_VARIABLES)}
                if not await self._spend(call_weight(params)):
                    return False
                raw = await self._get(ARCHIVE_URL, params, run)
                run.add(await store.upsert_observations(archive_observations(raw, site_key=loc["site_key"])))
                state["hourly_until"] = end.isoformat()
                await store.kv_set(key, state)
        return True

    async def backfill_all(self) -> None:
        if not await self._due("backfill", "backfill_every_min"):
            return
        for loc in await self._locations():
            if not await self.backfill_location(loc):
                self.ctx.log.info("histórico ERA5: presupuesto diario agotado; sigue en la próxima ejecución")
                return

    async def on_location_created(self, loc: dict) -> None:
        # Zona horaria y altitud reales desde el modelo; luego previsión inmediata y relleno histórico
        try:
            raw = await self._get(FORECAST_URL, {"latitude": loc["lat"], "longitude": loc["lon"], "timezone": "auto",
                                                 "current": "temperature_2m"})
            await self.ctx.store.update_location(loc["id"], timezone=enriched_timezone(loc.get("timezone"), raw),
                                                 elevation_m=raw.get("elevation"))
        except httpx.HTTPError:
            self.ctx.log.warning("no se pudo enriquecer la ubicación %s", loc["id"])
        await self.ingest_forecasts([loc])
        try:
            await self.ingest_flood()                           # ríos sin esperar a su hora
        except httpx.HTTPError as exc:
            self.ctx.log.warning("ríos de la ubicación nueva %s: %s", loc["id"], exc)
        await self.backfill_location(loc)

    # ------------------------------------------------------------------ servicios
    async def geocode(self, q: str, count: int = 8) -> tuple[list[dict], LicenseNotice]:
        raw = await self._get(GEOCODE_URL, {"name": q, "count": count, "language": "es", "format": "json"},
                              interactive=True)
        return geocode_results(raw), LicenseNotice(source=SOURCE, license="CC-BY-4.0",
                                                   text="Geocoding: GeoNames vía Open-Meteo",
                                                   url="https://open-meteo.com/en/docs/geocoding-api")

    def _router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/current", summary="Tiempo actual en un punto cualquiera (bajo demanda)")
        async def current(lat: Annotated[float, Query(ge=-90, le=90)], lon: Annotated[float, Query(ge=-180, le=180)]):
            params = {"latitude": round(lat, 4), "longitude": round(lon, 4), "current": ",".join(CURRENT_VARIABLES),
                      "timezone": "GMT", "wind_speed_unit": "ms"}
            try:
                data = normalize_current(await self._get(FORECAST_URL, params, interactive=True))
            except (httpx.HTTPError, KeyError, ValueError, TimeoutError) as exc:
                self.ctx.log.warning("open-meteo current falló: %s", exc)
                raise SourceUnavailable(SOURCE, type(exc).__name__) from exc
            return envelope(data, sources=[SOURCE], freshness={SOURCE: Freshness(ingested_at=utcnow(), stale=False)},
                            license_notices=[NOTICE])

        @router.get("/models", summary="Modelos consultados y su cobertura")
        async def models():
            return envelope({"models": FORECAST_MODELS,
                             "unavailable": [{"site_key": s, "model": m} for (s, m) in self._unavailable]})

        return router


def create_plugin() -> Plugin:
    return OpenMeteoPlugin()

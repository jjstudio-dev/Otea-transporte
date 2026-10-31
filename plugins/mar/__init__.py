"""Mar: oleaje, mar de viento, mar de fondo, temperatura del agua, marea y corriente por ubicación costera.

Fuente: Marine API de Open-Meteo (sin key, CC BY 4.0; verificada el 21-10-2026). Una petición por ubicación cada
3 h, con 16 variables (peso 1,6 según la cuota ponderada de Open-Meteo). El nivel del mar es de modelo: sirve
para ver pleamares y bajamares, no para navegar. En un punto de interior la API devuelve todo nulo; la ubicación
se marca sin costa 7 días (en `kv`, para que la ruta lo sepa) y no se vuelve a preguntar.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter

from dash_core.sdk import (
    ApiError,
    CoreContext,
    IngestResult,
    LicenseNotice,
    NearbyItem,
    Plugin,
    WeightedRateLimiter,
    envelope,
    iso,
    parse_iso,
    utcnow,
)

from .normalize import (
    MARINE_VARIABLES,
    beach_rating,
    douglas,
    marine_records,
    surf_rating,
    tide_extremes,
    value_at,
)

SOURCE = "mar"
PRODUCT = "marine"
MODEL = "marine"
URL = "https://marine-api.open-meteo.com/v1/marine"
NOTICE = LicenseNotice(source=SOURCE, license="CC-BY-4.0", text="Marine data by Open-Meteo.com",
                       url="https://open-meteo.com/en/docs/marine-weather-api")
NO_COAST_S = 7 * 86400
CHART_VARIABLES = ["wave_height", "swell_wave_height", "sea_level_height_msl"]
CURRENT_VARIABLES = "wave_height,wave_direction,wave_period,ocean_current_velocity,ocean_current_direction"
GRID_KEY = "mar:rejilla"
# Puntos de mar abierto junto al litoral español (lat, lon): una sola petición multipunto cada 3 h, sin ubicaciones.
GRID = [
    (43.7, -8.2), (43.8, -5.6), (43.6, -2.0), (43.0, -9.5), (42.2, -9.2), (41.2, -9.0), (39.0, -9.7), (37.2, -9.2),
    (36.7, -7.6), (36.2, -6.6), (36.0, -5.5), (36.5, -4.4), (36.6, -2.5), (37.5, -0.5), (38.7, 0.3), (39.4, 0.3),
    (40.5, 1.0), (41.2, 2.3), (42.2, 3.6), (39.5, 3.4), (39.7, 4.3), (38.8, 1.5), (28.2, -16.2), (28.7, -13.7),
    (27.8, -15.4), (28.6, -18.1), (35.0, -3.0), (36.0, -2.0),
]


def call_weight(params: dict) -> float:
    """Peso según Open-Meteo: más de 14 días o más de 10 variables cuentan como varias llamadas."""
    days = int(params.get("forecast_days", 7)) + int(params.get("past_days", 0))
    return max(1.0, days / 14) * max(1.0, len(params["hourly"].split(",")) / 10)


class MarPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        # La cuota de Open-Meteo es por IP y la comparte con el plugin open-meteo: aquí se usa muy poco
        self._per_minute = WeightedRateLimiter(60, 60)
        ctx.add_task("marine", self.ingest, "27 */3 * * *", run_on_start=True)   # ECMWF WAM: cada 6 h
        ctx.add_task("marine-grid", self.ingest_grid, "37 */3 * * *", run_on_start=True)
        ctx.subscribe("location.created", self.on_location_created)
        ctx.provide("nearby", self.nearby)                          # mar gruesa prevista
        router = APIRouter()

        @router.get("/{location_id}", summary="Estado del mar, mareas y valoración de playa y surf")
        async def summary(location_id: str):
            loc = await ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            data = await self.summary(loc)
            return envelope(data, sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        @router.get("/oleaje/mapa", summary="Oleaje actual de las ubicaciones costeras, para pintarlo en el mapa")
        async def wave_map():
            data = await self.wave_points() + await self.grid_map_points()
            return envelope(data, sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        ctx.add_router(router)

    async def ingest_grid(self) -> None:
        """Oleaje y corriente ahora en los puntos de `GRID`: una petición multipunto, guardada en `kv`."""
        params = {"latitude": ",".join(str(la) for la, _ in GRID), "longitude": ",".join(str(lo) for _, lo in GRID),
                  "current": CURRENT_VARIABLES, "timezone": "GMT"}
        async with self.ctx.ingest(SOURCE, "marine-grid") as run:
            await self._per_minute.acquire(float(len(GRID)))
            resp = await self.ctx.http.get(URL, params=params)
            run.calls += 1
            resp.raise_for_status()
            points = grid_points(resp.json())
            await self.ctx.store.kv_set(GRID_KEY, {"fetched_at": iso(utcnow()), "points": points})
            run.add(IngestResult(read=len(points), accepted=len(points)))

    async def wave_points(self, now: datetime | None = None) -> list[dict]:
        """Ola, periodo y dirección ahora en cada ubicación con costa. `wave_direction` es de dónde viene el oleaje."""
        now = now or utcnow()
        t_now = iso(now)
        out = []
        for loc in await self.ctx.store.list_locations():
            issue = (await self.ctx.store.latest_forecast(
                loc["site_key"], ["wave_height", "wave_direction", "wave_period", "sea_surface_temperature",
                 "ocean_current_velocity", "ocean_current_direction"],
                models=[MODEL], start=iso(now - timedelta(hours=18)), end=iso(now + timedelta(hours=6)))).get(MODEL)
            if issue is None:
                continue
            cur = {var: value_at(pts or [], t_now) for var, pts in issue["series"].items()}
            if cur.get("wave_height") is None:
                continue
            out.append({"id": loc["id"], "name": loc["name"], "lat": loc["lat"], "lon": loc["lon"],
                        "wave_height": cur["wave_height"], "wave_direction": cur.get("wave_direction"),
                        "wave_period": cur.get("wave_period"), "sea_state": douglas(cur["wave_height"]),
                        "sea_surface_temperature": cur.get("sea_surface_temperature"),
                        "current_ms": cur.get("ocean_current_velocity"),
                        "current_direction": cur.get("ocean_current_direction"), "grid": False})
        return out

    async def grid_map_points(self) -> list[dict]:
        saved = await self.ctx.store.kv_get(GRID_KEY) or {}
        return saved.get("points", [])

    def _no_coast_key(self, site_key: str) -> str:
        return f"mar:sin_costa:{site_key}"

    async def on_location_created(self, loc: dict) -> None:
        await self.ingest([loc])

    async def ingest(self, locations: list[dict] | None = None) -> None:
        locs = locations if locations is not None else await self.ctx.store.list_locations()
        if not locs:
            return
        now = utcnow()
        issued = iso(now.replace(minute=0, second=0, microsecond=0))
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            for loc in locs:
                key = self._no_coast_key(loc["site_key"])
                until = await self.ctx.store.kv_get(key)
                if until and parse_iso(until) > now:
                    continue
                params = {"latitude": round(loc["lat"], 4), "longitude": round(loc["lon"], 4), "timezone": "GMT",
                          "hourly": ",".join(MARINE_VARIABLES), "past_days": 1, "forecast_days": 7}
                await self._per_minute.acquire(call_weight(params))
                resp = await self.ctx.http.get(URL, params=params)
                run.calls += 1
                resp.raise_for_status()
                records = marine_records(resp.json(), site_key=loc["site_key"], issued_at=issued)
                if not records:
                    await self.ctx.store.kv_set(key, iso(now + timedelta(seconds=NO_COAST_S)))
                    continue
                run.add(await self.ctx.store.upsert_forecast_issue(records))

    async def nearby(self, locations: list[dict], radius_km: float | None = None,
                     now: datetime | None = None) -> list[NearbyItem]:
        """Ola máxima prevista en las próximas 24 h en cada ubicación costera, si es mar gruesa o más."""
        now = now or utcnow()
        out = []
        for loc in locations:
            fc = (await self.ctx.store.latest_forecast(loc["site_key"], ["wave_height"], models=[MODEL],
                                                       start=iso(now), end=iso(now + timedelta(hours=24)))).get(MODEL)
            points = [p for p in (fc or {}).get("series", {}).get("wave_height", []) if p[1] is not None]
            if not points:
                continue
            t, h = max(points, key=lambda p: p[1])
            level = sea_level(h)
            if level:
                state = douglas(h)["name"]
                out.append(NearbyItem(kind="sea", title=f"Mar {state}: olas de hasta {h:.1f} m", level=level,
                                      family="mar", detail=f"Máximo previsto en las próximas 24 h ({t})",
                                      lat=loc["lat"], lon=loc["lon"], location_id=loc["id"], observed_at=t,
                                      id=f"mar:{loc['id']}"))
        return out

    async def summary(self, loc: dict, now: datetime | None = None) -> dict:
        """Lo que pinta el widget: ahora, estado del mar, mareas de 48 h, valoración y serie para la gráfica."""
        site_key = loc["site_key"]
        now = now or utcnow()
        start, end = iso(now - timedelta(hours=6)), iso(now + timedelta(hours=48))
        latest = await self.ctx.store.latest_forecast(site_key, MARINE_VARIABLES, models=[MODEL],
                                                      start=iso(now - timedelta(hours=18)), end=end)
        issue = latest.get(MODEL)
        if issue is None:
            no_coast = bool(await self.ctx.store.kv_get(self._no_coast_key(site_key)))
            return {"status": "no_coast" if no_coast else "pending", "location_id": loc["id"]}
        series = issue["series"]
        t_now = iso(now)
        cur = {var: value_at(series.get(var) or [], t_now) for var in MARINE_VARIABLES}
        # Viento y aire de la previsión de open-meteo, si ese plugin está activo
        weather = (await self.ctx.store.latest_forecast(site_key, ["wind_speed_10m", "temperature_2m"],
                                                        models=["best_match"], start=start, end=end)
                   ).get("best_match", {}).get("series", {})
        wind = value_at(weather.get("wind_speed_10m") or [], t_now)
        air = value_at(weather.get("temperature_2m") or [], t_now)
        tides = [x for x in tide_extremes(series.get("sea_level_height_msl") or []) if x["t"] >= t_now]
        return {
            "status": "ok",
            "location_id": loc["id"],
            "issued_at": issue["issued_at"],
            "now": cur,
            "sea_state": douglas(cur["wave_height"]),
            "beach": beach_rating(wave_m=cur["wave_height"], wind_ms=wind, sea_c=cur["sea_surface_temperature"],
                                  air_c=air),
            "surf": surf_rating(swell_m=cur["swell_wave_height"], period_s=cur["swell_wave_period"], wind_ms=wind),
            "wind_speed_10m": wind,
            "tides": tides[:4],
            "series": {var: [p for p in series.get(var) or [] if start <= p[0] <= end] for var in CHART_VARIABLES},
        }


def grid_points(raw: list | dict) -> list[dict]:
    """Puntos del multipunto con oleaje (los de tierra devuelven nulos y se descartan). Corriente en m/s."""
    out = []
    for item in raw if isinstance(raw, list) else [raw]:
        cur = item.get("current") or {}
        height = cur.get("wave_height")
        if height is None:
            continue
        speed = cur.get("ocean_current_velocity")
        out.append({"id": f"grid:{item['latitude']:.2f},{item['longitude']:.2f}", "name": "Mar abierto",
                    "lat": item["latitude"], "lon": item["longitude"], "wave_height": height,
                    "wave_direction": cur.get("wave_direction"), "wave_period": cur.get("wave_period"),
                    "sea_state": douglas(height), "sea_surface_temperature": None,
                    "current_ms": None if speed is None else round(speed / 3.6, 3),
                    "current_direction": cur.get("ocean_current_direction"), "grid": True})
    return out


def sea_level(height_m: float | None) -> str | None:
    """Nivel por la ola máxima prevista: gruesa (2,5 m) amarillo, muy gruesa (4 m) naranja, arbolada (6 m) rojo."""
    if height_m is None:
        return None
    return "red" if height_m >= 6 else "orange" if height_m >= 4 else "yellow" if height_m >= 2.5 else None


def create_plugin() -> Plugin:
    return MarPlugin()

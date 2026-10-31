"""Incendios: riesgo de incendio (EFFIS) en el mapa y «incendio con viento hacia ti» en «Lo importante cerca».

- Capas del Sistema Europeo de Información de Incendios Forestales (EFFIS, Copernicus; WMS verificado el
  21-10-2026): índice meteorológico de peligro de incendio FWI del día y áreas quemadas de la temporada.
- Regla propia: para cada ubicación, el foco de FIRMS de las últimas 24 h más cercano a menos de 30 km. Si el
  viento previsto en la ubicación sopla desde el foco hacia ella, sube de nivel (naranja; rojo a menos de 10 km).
  Comparte identificador con el evento del core, así que no sale repetido: se queda el más grave.
Necesita los focos del addon firms y el viento del addon open-meteo; sin ellos no aporta nada.
"""

from datetime import timedelta

from dash_core.sdk import CoreContext, NearbyItem, Plugin, iso, utcnow

from .normalize import NEAR_KM, bearing, level, toward

COMPASS = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]


def compass(deg: float) -> str:
    return COMPASS[round(deg / 45) % 8]


def _first(points: list | None) -> float | None:
    return next((p[1] for p in points or [] if p[1] is not None), None)


class IncendiosPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.provide("nearby", self.nearby)

    async def _wind(self, loc: dict) -> tuple[float | None, float | None]:
        now = utcnow()
        fc = (await self.ctx.store.latest_forecast(loc["site_key"], ["wind_direction_10m", "wind_speed_10m"],
                                                   models=["best_match"], start=iso(now - timedelta(hours=1)),
                                                   end=iso(now + timedelta(hours=2)))).get("best_match") or {}
        s = fc.get("series", {})
        return _first(s.get("wind_direction_10m")), _first(s.get("wind_speed_10m"))

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        out = []
        since = iso(utcnow() - timedelta(hours=24))
        for loc in locations:
            fires = await self.ctx.store.query_events(types=["fire"], start=since,
                                                      near=(loc["lat"], loc["lon"], NEAR_KM), limit=200)
            if not fires:
                continue
            nearest = min(fires, key=lambda f: f["distance_km"])
            wind_from, wind_ms = await self._wind(loc)
            is_toward = toward(nearest, loc, wind_from, wind_ms)
            lv = level(nearest["distance_km"], is_toward)
            if lv is None:
                continue
            side = compass(bearing(loc["lat"], loc["lon"], nearest["lat"], nearest["lon"]))
            title = (f"Incendio a {nearest['distance_km']:.0f} km al {side} con el viento hacia {loc['name']}"
                     if is_toward else f"Foco de calor a {nearest['distance_km']:.0f} km al {side} de {loc['name']}")
            detail = (f"{len(fires)} foco(s) en 24 h a menos de {NEAR_KM} km. Viento del {compass(wind_from)} a "
                      f"{wind_ms * 3.6:.0f} km/h" if wind_from is not None and wind_ms is not None
                      else f"{len(fires)} foco(s) en 24 h a menos de {NEAR_KM} km")
            out.append(NearbyItem(kind="fire", title=title, level=lv, family="riesgos", detail=detail + ".",
                                  lat=nearest["lat"], lon=nearest["lon"], location_id=loc["id"],
                                  observed_at=nearest["started_at"], url=nearest.get("url"),
                                  id=f"event:{nearest['source']}:{nearest['external_id']}"))
        return out


def create_plugin() -> Plugin:
    return IncendiosPlugin()

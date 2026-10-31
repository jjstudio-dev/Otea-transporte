"""Normalización pura del addon nieve (sin E/S; se prueba con fixtures reales de Open-Meteo).

Verificado el 21-10-2026: con `elevation=` Open-Meteo ajusta el punto a esa cota (temperatura, nieve), y con
varias coordenadas separadas por comas responde una lista, una entrada por punto y en el mismo orden. La nieve
nueva (`snowfall`) llega en cm y el espesor (`snow_depth`) en m; aquí todo se pasa a m.
"""

import math
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from dash_core.sdk import iso, norm_iso, parse_iso

HOURLY_VARIABLES = [
    "temperature_2m", "snowfall", "snow_depth", "freezing_level_height", "wind_speed_10m", "wind_gusts_10m",
    "cloud_cover", "weather_code",
]
_TO_SI = {"cm": 0.01}
ZONES = {"pirineo": "Pirineo y Andorra", "centro-sur": "Sierra Nevada y centro", "norte": "Norte y Cantábrica",
         "alpes": "Alpes"}
CATALOG_FILE = Path(__file__).with_name("estaciones.yaml")


def load_catalog(path: Path = CATALOG_FILE) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["estaciones"]


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def nearby(catalog: list[dict], locations: list[dict], radius_km: float) -> list[str]:
    """Estaciones a menos de `radius_km` de alguna ubicación, de la más cercana a la más lejana."""
    best: dict[str, float] = {}
    for st in catalog:
        for loc in locations:
            d = distance_km(st["lat"], st["lon"], loc["lat"], loc["lon"])
            if d <= radius_km and d < best.get(st["id"], math.inf):
                best[st["id"]] = d
    return sorted(best, key=best.get)


def points(stations: list[dict]) -> list[tuple[str, str, dict]]:
    """Dos puntos por estación: (id, 'base' | 'cima', estación)."""
    return [(st["id"], level, st) for st in stations for level in ("base", "cima")]


def point_series(raw: Any) -> list[dict[str, list]]:
    """Lista de {variable: [[iso, valor SI], …]} por punto, en el orden de la petición."""
    out = []
    for item in raw if isinstance(raw, list) else [raw]:
        hourly = item.get("hourly") or {}
        units = item.get("hourly_units") or {}
        times = [norm_iso(t) for t in hourly.get("time", [])]
        series = {}
        for var, values in hourly.items():
            if var == "time":
                continue
            f = _TO_SI.get(units.get(var, ""), 1.0)
            series[var] = [[t, None if v is None else round(v * f, 4)] for t, v in zip(times, values, strict=False)]
        out.append(series)
    return out


def _window(series: list[list], start: str, end: str) -> list[float]:
    return [v for t, v in series if start <= t < end and v is not None]


def _at(series: list[list], when: str) -> float | None:
    past = [v for t, v in series if t <= when and v is not None]
    return past[-1] if past else None


def snow_quality(*, depth_m: float | None, new_24h_m: float, new_72h_m: float, temp_now: float | None,
                 tmax_72h: float | None, tmin_72h: float | None, gust_24h: float | None) -> dict[str, str]:
    """Calidad de la nieve en la cima, estimada a partir del modelo (no es una observación)."""
    if (depth_m or 0) < 0.05 and new_72h_m < 0.02:
        return {"code": "none", "label": "Sin nieve", "note": "El modelo no da nieve en la cota alta"}
    if new_24h_m >= 0.05 and gust_24h is not None and gust_24h >= 15:
        return {"code": "wind", "label": "Venteada", "note": "Nieve nueva con viento fuerte: placas y acumulaciones"}
    if new_72h_m >= 0.10 and tmax_72h is not None and tmax_72h <= 0:
        return {"code": "powder", "label": "Polvo", "note": "Nieve nueva y fría"}
    if temp_now is not None and temp_now > 1 and (new_72h_m >= 0.05 or (tmin_72h is not None and tmin_72h > 0)):
        return {"code": "wet", "label": "Húmeda o pesada", "note": "Sin helada: nieve blanda y pesada"}
    if tmax_72h is not None and tmin_72h is not None and tmax_72h > 1 and tmin_72h < -2:
        return {"code": "spring", "label": "Primavera (transformada)",
                "note": "Hiela de noche y se ablanda de día: dura a primera hora"}
    if tmax_72h is not None and tmax_72h <= 0:
        return {"code": "hard", "label": "Dura o compacta", "note": "Varios días sin nevar y sin deshielo"}
    return {"code": "packed", "label": "Compacta", "note": "Sin nieve nueva reciente"}


def station_summary(station: dict, base: dict[str, list], cima: dict[str, list], now: str) -> dict[str, Any]:
    """Resumen de una estación a partir de las series de sus dos puntos, en el instante `now` (ISO)."""
    t = parse_iso(now)

    def h(hours: int) -> str:
        return iso(t + timedelta(hours=hours))

    sf = cima.get("snowfall") or []
    temps = cima.get("temperature_2m") or []
    new_24 = round(sum(_window(sf, h(-24), now)), 3)
    new_72 = round(sum(_window(sf, h(-72), now)), 3)
    t72 = _window(temps, h(-72), now)
    gust_24 = _window(cima.get("wind_gusts_10m") or [], h(-24), now)
    depth_cima = _at(cima.get("snow_depth") or [], now)
    temp_now = _at(temps, now)
    days = []
    for d in range(7):
        start, end = h(24 * d), h(24 * (d + 1))
        tw = _window(temps, start, end)
        fl = _window(cima.get("freezing_level_height") or [], start, end)
        days.append({"from": start, "snowfall_m": round(sum(_window(sf, start, end)), 3),
                     "temp_min": min(tw, default=None), "temp_max": max(tw, default=None),
                     "freezing_level_min": min(fl, default=None)})
    return {
        "id": station["id"], "name": station["nombre"], "country": station["pais"], "zone": station["zona"],
        "lat": station["lat"], "lon": station["lon"], "base_m": station["base"], "top_m": station["cima"],
        "url": station.get("url"),
        "at": now,
        "depth_base_m": _at(base.get("snow_depth") or [], now),
        "depth_top_m": depth_cima,
        "new_24h_m": new_24,
        "new_72h_m": new_72,
        "temp_base": _at(base.get("temperature_2m") or [], now),
        "temp_top": temp_now,
        "wind_top": _at(cima.get("wind_speed_10m") or [], now),
        "gust_top": _at(cima.get("wind_gusts_10m") or [], now),
        "freezing_level": _at(cima.get("freezing_level_height") or [], now),
        "weather_code": _at(cima.get("weather_code") or [], now),
        "quality": snow_quality(depth_m=depth_cima, new_24h_m=new_24, new_72h_m=new_72, temp_now=temp_now,
                                tmax_72h=max(t72, default=None), tmin_72h=min(t72, default=None),
                                gust_24h=max(gust_24, default=None)),
        "forecast": days,
    }

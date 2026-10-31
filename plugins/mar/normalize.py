"""Normalización pura del addon mar (sin E/S; se prueba con fixtures reales de la Marine API de Open-Meteo).

Las variables se verificaron el 21-10-2026 en Cádiz: oleaje total, mar de viento, mar de fondo primario y
secundario, temperatura del mar, nivel del mar con marea (`sea_level_height_msl`) y corriente. En un punto de
interior la API responde con todo nulo.
"""

from datetime import timedelta
from typing import Any

from dash_core.sdk import Forecast, iso, norm_iso, parse_iso

MARINE_VARIABLES = [
    "wave_height", "wave_direction", "wave_period",
    "wind_wave_height", "wind_wave_direction", "wind_wave_period",
    "swell_wave_height", "swell_wave_direction", "swell_wave_period",
    "secondary_swell_wave_height", "secondary_swell_wave_direction", "secondary_swell_wave_period",
    "sea_surface_temperature", "sea_level_height_msl", "ocean_current_velocity", "ocean_current_direction",
]
# La API da la corriente en km/h; el core guarda unidades SI
_TO_SI = {"km/h": 1 / 3.6}

# Escala Douglas de estado del mar por altura significativa (m): (límite superior, grado, nombre)
DOUGLAS = [
    (0.0, 0, "calma"), (0.1, 1, "rizada"), (0.5, 2, "marejadilla"), (1.25, 3, "marejada"),
    (2.5, 4, "fuerte marejada"), (4.0, 5, "gruesa"), (6.0, 6, "muy gruesa"), (9.0, 7, "arbolada"),
    (14.0, 8, "montañosa"), (float("inf"), 9, "enorme"),
]


def marine_records(raw: dict[str, Any], *, site_key: str, issued_at: str, source: str = "mar",
                   model: str = "marine") -> list[Forecast]:
    """Registros horarios de una respuesta. Lista vacía si todo es nulo (punto de interior)."""
    hourly = raw.get("hourly") or {}
    units = raw.get("hourly_units") or {}
    times = [norm_iso(t) for t in hourly.get("time", [])]
    out: list[Forecast] = []
    for var, values in hourly.items():
        if var == "time":
            continue
        factor = _TO_SI.get(units.get(var, ""), 1.0)
        for t, v in zip(times, values, strict=False):
            if v is not None:
                out.append(Forecast(source, model, site_key, var, "hourly", issued_at, t, round(float(v) * factor, 4)))
    return out


def tide_extremes(points: list[list]) -> list[dict[str, Any]]:
    """Pleamares y bajamares de una serie horaria [[iso, m], …].

    Un extremo es un punto mayor (o menor) que sus vecinos; la hora y la altura se afinan con una parábola por los
    tres puntos, porque la marea real no cae en la hora en punto.
    """
    pts = [(t, v) for t, v in points if v is not None]
    out: list[dict[str, Any]] = []
    for i in range(1, len(pts) - 1):
        (_, a), (t, b), (_, c) = pts[i - 1], pts[i], pts[i + 1]
        if b > a and b >= c:
            kind = "high"
        elif b < a and b <= c:
            kind = "low"
        else:
            continue
        den = a - 2 * b + c
        off = 0.5 * (a - c) / den if den else 0.0          # en horas, entre -0.5 y 0.5
        height = b - 0.25 * (a - c) * off
        when = parse_iso(t) + timedelta(hours=off)
        out.append({"t": iso(when.replace(second=0, microsecond=0)), "h": round(height, 2), "type": kind})
    return out


def douglas(height_m: float | None) -> dict[str, Any] | None:
    if height_m is None:
        return None
    for limit, grade, name in DOUGLAS:
        if height_m <= limit:
            return {"grade": grade, "name": name}
    return None


def beach_rating(*, wave_m: float | None, wind_ms: float | None, sea_c: float | None,
                 air_c: float | None) -> dict[str, Any] | None:
    """Día de playa (estimación propia): bueno, regular o malo. Sin oleaje no se valora."""
    if wave_m is None:
        return None
    reasons: list[str] = []
    score = 2                                      # 2 bueno, 1 regular, 0 malo

    def worse(level: int, reason: str) -> None:
        nonlocal score
        score = min(score, level)
        reasons.append(reason)

    if wave_m > 1.25:
        worse(0, "mar de marejada o más")
    elif wave_m > 0.5:
        worse(1, "algo de ola")
    if wind_ms is not None and wind_ms > 10:
        worse(0, "viento fuerte")
    elif wind_ms is not None and wind_ms > 6:
        worse(1, "viento moderado")
    if sea_c is not None and sea_c < 18:
        worse(1, "agua fría")
    if air_c is not None and air_c < 20:
        worse(1, "aire fresco")
    return {"level": ("malo", "regular", "bueno")[score], "reasons": reasons}


def surf_rating(*, swell_m: float | None, period_s: float | None, wind_ms: float | None) -> dict[str, Any] | None:
    """Surf (estimación propia): mar de fondo con periodo y poco viento."""
    if swell_m is None or period_s is None:
        return None
    if swell_m < 0.5 or period_s < 6:
        level = "flojo"
    elif swell_m > 3.5:
        level = "solo expertos"
    elif period_s >= 9 and 0.8 <= swell_m <= 2.5 and (wind_ms is None or wind_ms <= 6):
        level = "bueno"
    else:
        level = "regular"
    return {"level": level}


def value_at(series: list[list], when: str) -> float | None:
    """Valor de la hora más cercana a `when` (ISO), o None si la serie está vacía."""
    if not series:
        return None
    target = parse_iso(when)
    best = min(series, key=lambda p: abs((parse_iso(p[0]) - target).total_seconds()))
    return best[1]

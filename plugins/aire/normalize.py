"""Normalización pura del addon aire: del modelo CAMS (guardado por open-meteo) al registro de un lugar del mapa."""

from datetime import datetime
from typing import Any

from dash_core.sdk import parse_iso

VARIABLES = ["european_aqi", "pm2_5", "pm10", "nitrogen_dioxide", "ozone", "dust"]
# Índice europeo de calidad del aire (EEA): límite superior de cada banda, nombre y color de la leyenda oficial
BANDS = (
    (20, "Buena", "#50f0e6"), (40, "Razonable", "#50ccaa"), (60, "Moderada", "#f0e641"),
    (80, "Mala", "#ff5050"), (100, "Muy mala", "#960032"), (float("inf"), "Extremadamente mala", "#7d2181"),
)
MAX_AGE_H = 3        # un valor del modelo a más de 3 h de la hora pedida no se da por «actual»


def band(aqi: float | None) -> dict[str, Any]:
    if aqi is None:
        return {"index": None, "label": "Sin dato", "color": "#94a3b8"}
    for i, (top, label, color) in enumerate(BANDS):
        if aqi <= top:
            return {"index": i, "label": label, "color": color}
    raise AssertionError("inalcanzable: la última banda es infinita")


def value_at(points: list[list], when: datetime) -> tuple[str, float] | None:
    """El punto [hora, valor] de la serie más cercano a `when` (no nulo y a menos de MAX_AGE_H)."""
    best = None
    for t, v in points:
        if v is None:
            continue
        gap = abs((parse_iso(t) - when).total_seconds())
        if gap <= MAX_AGE_H * 3600 and (best is None or gap < best[0]):
            best = (gap, t, v)
    return (best[1], best[2]) if best else None


def record(loc: dict, series: dict[str, list], when: datetime, issued_at: str | None) -> dict[str, Any] | None:
    """Registro de una ubicación; None si el modelo no da ni el índice ni ninguna concentración."""
    values = {var: value_at(series.get(var) or [], when) for var in VARIABLES}
    if not any(values.values()):
        return None
    aqi = values["european_aqi"]
    return {"id": loc["id"], "name": loc["name"], "lat": loc["lat"], "lon": loc["lon"],
            "aqi": round(aqi[1]) if aqi else None, "band": band(aqi[1] if aqi else None),
            "pm2_5": values["pm2_5"][1] if values["pm2_5"] else None,
            "pm10": values["pm10"][1] if values["pm10"] else None,
            "no2": values["nitrogen_dioxide"][1] if values["nitrogen_dioxide"] else None,
            "o3": values["ozone"][1] if values["ozone"] else None,
            "dust": values["dust"][1] if values["dust"] else None,
            "valid_at": (aqi or next(v for v in values.values() if v))[0], "issued_at": issued_at}

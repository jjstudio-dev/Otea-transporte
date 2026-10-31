"""Cálculo puro del addon incendios: ¿empuja el viento un foco cercano hacia la ubicación?"""

import math
from typing import Any

TOWARD_DEG = 35          # el viento va «hacia ti» si su rumbo difiere menos de esto del rumbo foco → ubicación
MIN_WIND_MS = 3.0
NEAR_KM = 30
VERY_NEAR_KM = 10


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Rumbo inicial de 1 a 2, en grados desde el norte (0–360)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def toward(fire: dict[str, Any], loc: dict[str, Any], wind_from_deg: float | None, wind_ms: float | None) -> bool:
    """El viento (dirección meteorológica: de dónde viene) lleva del foco a la ubicación."""
    if wind_from_deg is None or wind_ms is None or wind_ms < MIN_WIND_MS:
        return False
    goes_to = (wind_from_deg + 180) % 360
    return angle_diff(goes_to, bearing(fire["lat"], fire["lon"], loc["lat"], loc["lon"])) <= TOWARD_DEG


def level(distance_km: float, is_toward: bool) -> str | None:
    if distance_km > NEAR_KM:
        return None
    if is_toward:
        return "red" if distance_km <= VERY_NEAR_KM else "orange"
    return "orange" if distance_km <= VERY_NEAR_KM else "yellow"

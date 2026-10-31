"""Normalización pura del addon espacio: lanzamientos (Launch Library 2) y auroras (NOAA SWPC OVATION)."""

import math
from typing import Any

from dash_core.sdk import norm_iso

AURORA_VIEW_KM = 1000        # la aurora (a ~110 km de altura) se ve en el horizonte hasta ~1000 km
AURORA_MIN_PCT = 10
NEAR_PAD_KM = 1500
DONE = {"Success", "Failure", "Partial Failure"}


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def launches(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Próximos lanzamientos (los ya hechos se quitan) con su base y su estado."""
    out = []
    for r in payload.get("results") or []:
        status = (r.get("status") or {}).get("abbrev")
        if status in DONE:
            continue
        pad = r.get("pad") or {}
        lat, lon = pad.get("latitude"), pad.get("longitude")
        out.append({"id": r.get("id"), "name": r.get("name"), "net": norm_iso(r["net"]) if r.get("net") else None,
                    "status": status, "provider": (r.get("launch_service_provider") or {}).get("name"),
                    "pad": pad.get("name"), "place": (pad.get("location") or {}).get("name"),
                    "lat": float(lat) if lat not in (None, "") else None,
                    "lon": float(lon) if lon not in (None, "") else None,
                    "mission": ((r.get("mission") or {}).get("description") or "")[:300] or None,
                    "url": f"https://ll.thespacedevs.com/2.3.0/launches/{r.get('id')}/"})
    return out


def aurora_grid(payload: dict[str, Any]) -> dict[str, Any]:
    """OVATION: [[lon 0–359, lat, %], …] → {observed, forecast, cells} solo con las celdas con probabilidad."""
    cells = [[(c[0] + 180) % 360 - 180, c[1], c[2]] for c in payload.get("coordinates") or [] if c[2] > 0]
    return {"observed_at": norm_iso(payload["Observation Time"]) if payload.get("Observation Time") else None,
            "forecast_at": norm_iso(payload["Forecast Time"]) if payload.get("Forecast Time") else None,
            "cells": cells}


def aurora_chance(cells: list[list], lat: float, lon: float) -> int:
    """Probabilidad máxima de aurora en el cielo visible desde el punto (hacia el polo y a menos de ~1000 km)."""
    best = 0
    for clon, clat, pct in cells:
        if pct <= best or (clat - lat) * (1 if lat >= 0 else -1) < 0:
            continue
        if abs(clat - lat) > 10 or distance_km(lat, lon, clat, clon) > AURORA_VIEW_KM:
            continue
        best = int(pct)
    return best

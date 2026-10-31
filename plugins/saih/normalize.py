"""Normalización pura del addon saih (sin E/S; se prueba con capturas reales de las páginas del SAIH).

SAIH Júcar (saih.chj.es, verificado el 21-10-2026): las páginas `mapa-aforos`, `mapa-lluvias` y `mapa-embalses`
llevan sus datos como JSON dentro del HTML (`let aforos = [...]`, `let estaciones = [...]`, `let embalses = [...]`).
Cada estación transmite cada 5 minutos; los datos son provisionales (sin depurar). Las coordenadas van en UTM
huso 30 ETRS89 (EPSG:25830) con los nombres cambiados: `fldNCoordGPSLat` es la X y `fldNCoordGPSLon` la Y.

Estado de un aforo, igual que el mapa del SAIH: error de medición si `estadosVariable[1] == 1`; sin dato actual si
la última comunicación tiene más de 25 minutos; si no, nivel por los umbrales oficiales de la estación
(`fldFUmbralBajo` amarillo, `fldFUmbralMedio` naranja, `fldFUmbralAlto` rojo).
"""

import json
import math
from datetime import datetime
from typing import Any

from dash_core.sdk import norm_iso, parse_iso

STALE_MIN = 25
LEVELS = ["green", "yellow", "orange", "red"]
# Lluvia: umbrales orientativos del orden de los de Meteoalerta para el litoral valenciano (mm). No son los
# oficiales de cada zona: AEMET emite los avisos oficiales (plugin meteoalarm). Se cambian en Ajustes → Addons.
RAIN_THRESHOLDS = {"lluvia_1h": (30, 60, 90), "lluvia_12h": (80, 150, 250)}
# Embalses: metros que faltan hasta la cota de vertido
SPILL_YELLOW_M = 2.0
SPILL_ORANGE_M = 0.5
# Subida rápida: el caudal se multiplica por RISE_FACTOR en RISE_WINDOW_MIN y supera RISE_MIN_FRACTION del
# umbral amarillo (así no salta por pasar de 0,1 a 0,3 m³/s)
RISE_FACTOR = 2.0
RISE_WINDOW_MIN = 20
RISE_MIN_FRACTION = 0.3


def extract_array(html: str, name: str) -> list[dict[str, Any]]:
    """El array JSON de `let <name> = [...]` dentro de la página. Lista vacía si no está."""
    marker = f"let {name} = "
    start = html.find(marker)
    if start < 0:
        return []
    data, _ = json.JSONDecoder().raw_decode(html, start + len(marker))
    return data if isinstance(data, list) else []


def utm_to_latlon(x: float, y: float, zone: int = 30) -> tuple[float, float]:
    """UTM hemisferio norte (GRS80/WGS84) a latitud y longitud en grados (precisión < 1 m)."""
    a, f, k0 = 6378137.0, 1 / 298.257222101, 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
          + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    n1 = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    t1 = math.tan(p1) ** 2
    c1 = ep2 * math.cos(p1) ** 2
    r1 = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = (x - 500000.0) / (n1 * k0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (
        d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6
           + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(p1)
    return round(math.degrees(lat), 5), round(math.degrees(lon) + (zone - 1) * 6 - 180 + 3, 5)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _num(v: Any) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _stale(observed_at: str | None, now: datetime) -> bool:
    return observed_at is None or (now - parse_iso(observed_at)).total_seconds() > STALE_MIN * 60


def level_for(value: float | None, thresholds: tuple | list) -> str | None:
    """green, yellow, orange o red según los umbrales (amarillo, naranja, rojo); None sin valor o sin umbrales."""
    if value is None or not thresholds or not all(thresholds):
        return None
    y, o, r = thresholds
    return "red" if value >= r else "orange" if value >= o else "yellow" if value > y else "green"


def _place(item: dict) -> dict[str, Any]:
    x, y = _num(item.get("fldNCoordGPSLat")), _num(item.get("fldNCoordGPSLon"))
    lat, lon = utm_to_latlon(x, y) if x and y else (None, None)
    return {"lat": lat, "lon": lon, "town": item.get("fldTPoblacion"), "province": item.get("fldTProvincia")}


def gauges(items: list[dict], now: datetime, basin: str = "jucar") -> list[dict[str, Any]]:
    """Aforos (caudal en m³/s) con su estado y nivel."""
    out = []
    for it in items:
        flow = _round(it.get("lastValue"))
        at = norm_iso(it["fldDFechaComunicacion"]) if it.get("fldDFechaComunicacion") else None
        thresholds = [_num(it.get(k)) for k in ("fldFUmbralBajo", "fldFUmbralMedio", "fldFUmbralAlto")]
        error = (it.get("estadosVariable") or [0, 0])[1] == 1
        stale = _stale(at, now)
        state = "error" if error else "stale" if stale else "ok"
        out.append({
            "id": f"{basin}:{it['idVariable']}", "kind": "gauge", "basin": basin, "code": it.get("fldTCodigo"),
            "name": it.get("fldTNombre"), "variable": it.get("fldTNombreVariable"), "subbasin": it.get("fldTSubCuenca"),
            **_place(it), "flow_m3s": flow, "observed_at": at, "state": state,
            "thresholds_m3s": thresholds if all(thresholds) else None,
            "level": level_for(flow, thresholds) if state == "ok" else None,
            "url": f"https://saih.chj.es/aforos/{it['idVariable']}/chart",
        })
    return out


def rain_gauges(items: list[dict], now: datetime, basin: str = "jucar",
                thresholds: dict[str, tuple] = RAIN_THRESHOLDS) -> list[dict[str, Any]]:
    """Pluviómetros con la lluvia de 1, 4, 12 y 24 h (mm) y el nivel orientativo por 1 h y 12 h."""
    out = []
    for it in items:
        at = norm_iso(it["fecha_1h"]) if it.get("fecha_1h") else None
        rain = {k: (None if _num(it.get(k)) is None else round(_num(it.get(k)), 1))
                for k in ("lluvia_1h", "lluvia_4h", "lluvia_12h", "lluvia_24h")}
        stale = _stale(at, now)
        levels = [level_for(rain[k], t) for k, t in thresholds.items()] if not stale else []
        level = max((lv for lv in levels if lv), key=LEVELS.index, default=None)
        out.append({"id": f"{basin}:p{it['idEstacionRemota']}", "kind": "rain", "basin": basin,
                    "code": it.get("fldTCodigo"), "name": it.get("fldTNombre"), **_place(it), **rain,
                    "observed_at": at, "state": "stale" if stale else "ok", "level": level})
    return out


def reservoirs(items: list[dict], now: datetime, basin: str = "jucar",
               spill_m: tuple[float, float] = (SPILL_YELLOW_M, SPILL_ORANGE_M)) -> list[dict[str, Any]]:
    """Embalses: volumen (hm³ y % del máximo normal), margen hasta la cota de vertido y caudales (m³/s)."""
    out = []
    for it in items:
        vol, cap = _num(it.get("valorVolumenEmbalse")), _num(it.get("fldFVolumenNMN"))
        cota, spill = _num(it.get("valorCotaEmbalse")), _num(it.get("fldFCotaVertido"))
        at = it.get("fechaComunicacionCota") or it.get("fechaComunicacionVol")
        at = norm_iso(at) if at else None
        pct = round(100 * vol / cap, 1) if vol is not None and cap else None
        margin = round(spill - cota, 2) if cota is not None and spill is not None else None
        stale = _stale(at, now)
        # Por el margen hasta la cota de vertido, no por el %: en las presas de laminación (Escalona) el volumen
        # máximo normal no sirve de referencia y pasan del 100 % con decenas de metros de resguardo
        level = None
        if not stale and margin is not None:
            level = "orange" if margin <= spill_m[1] else "yellow" if margin <= spill_m[0] else "green"
        out.append({
            "id": f"{basin}:e{it['idEstacionRemota']}", "kind": "reservoir", "basin": basin,
            "code": it.get("fldTCodigo"), "name": it.get("fldTNombre"), "subbasin": it.get("fldTSubCuenca"),
            **_place(it), "volume_hm3": None if vol is None else round(vol, 2), "capacity_hm3": cap, "percent": pct,
            "level_m": None if cota is None else round(cota, 2), "spill_level_m": spill, "margin_m": margin,
            "inflow_m3s": _round(it.get("valorCaudalRecibido")), "outflow_m3s": _round(it.get("valorCaudalSalida")),
            "observed_at": at, "state": "stale" if stale else "ok", "level": level,
        })
    return out


def _round(v: Any) -> float | None:
    n = _num(v)
    return None if n is None else round(n, 2)


def rapid_rise(now_flow: float | None, before_flow: float | None, thresholds: list | None) -> bool:
    """¿El caudal se ha multiplicado por RISE_FACTOR en la ventana y ya es relevante para esa estación?"""
    if now_flow is None or before_flow is None or not thresholds:
        return False
    return now_flow >= RISE_MIN_FRACTION * thresholds[0] and now_flow >= RISE_FACTOR * max(before_flow, 0.1)


def near(items: list[dict], locations: list[dict], radius_km: float) -> list[dict]:
    """Elementos a menos de `radius_km` de alguna ubicación, con su distancia y la ubicación más cercana."""
    out = []
    for it in items:
        if it.get("lat") is None:
            continue
        best = min(((distance_km(it["lat"], it["lon"], loc["lat"], loc["lon"]), loc) for loc in locations),
                   key=lambda p: p[0], default=None)
        if best and best[0] <= radius_km:
            out.append({**it, "distance_km": round(best[0], 1), "near_location": best[1]["id"]})
    return sorted(out, key=lambda r: r["distance_km"])

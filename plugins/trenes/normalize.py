"""Normalización de los feeds GTFS-RT en JSON de Renfe (posiciones y retrasos). Puro, sin E/S."""

import re
from typing import Any

from dash_core.sdk import from_epoch

# Productos: cada uno tiene su feed y su prefijo de id (los números de vehículo de Cercanías y de AV/LD se solapan)
PRODUCTS = {
    "cercanias": {"suffix": "", "prefix": "cer", "label": "Cercanías, Rodalies y Feve"},
    "larga_distancia": {"suffix": "_LD", "prefix": "ld", "label": "Alta velocidad, Larga y Media distancia"},
    # FGC (Ferrocarrils de la Generalitat de Catalunya): feed protobuf propio, ver `fgc.py` y `pb.py`
    "fgc": {"suffix": None, "prefix": "fgc", "label": "FGC (Ferrocarrils de la Generalitat de Catalunya)"},
}
STATUS = {"STOPPED_AT": "stopped", "INCOMING_AT": "arriving", "IN_TRANSIT_TO": "moving"}
# Id de viaje de Cercanías: <servicio>X<n><línea>, p. ej. 3099X35713C5 → C5, 3099X23432T1 → T1
_LINE_RE = re.compile(r"X\d+(?P<line>[A-Z]+\d+[a-z]?)$")


def cercanias_line(trip_id: str | None) -> str | None:
    m = _LINE_RE.search(trip_id or "")
    return m.group("line") if m else None


def _stamp(value: Any, fallback: Any) -> str | None:
    try:
        return from_epoch(int(value if value is not None else fallback))
    except (TypeError, ValueError):
        return None


def parse_positions(doc: dict[str, Any], product: str) -> list[dict[str, Any]]:
    """Trenes con posición. `updated_at` es el instante de la medición (el del feed si el tren no trae el suyo)."""
    prefix = PRODUCTS[product]["prefix"]
    header_ts = (doc.get("header") or {}).get("timestamp")
    out = []
    for ent in doc.get("entity") or []:
        v = ent.get("vehicle") or {}
        pos = v.get("position") or {}
        lat, lon = pos.get("latitude"), pos.get("longitude")
        number = (v.get("vehicle") or {}).get("id")
        if lat is None or lon is None or not number:
            continue
        trip_id = (v.get("trip") or {}).get("tripId")
        out.append({
            "id": f"{prefix}:{number}",
            "number": str(number),
            "label": ((v.get("vehicle") or {}).get("label") or str(number)).strip(),
            "product": product,
            "trip_id": trip_id,
            "lat": lat, "lon": lon,
            "status": STATUS.get(v.get("currentStatus")),
            "stop_id": v.get("stopId"),
            "updated_at": _stamp(v.get("timestamp"), header_ts),
        })
    return out


def parse_trip_updates(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Retraso por viaje. `delay_s` es null si el feed no lo da (nunca se inventa un 0); negativo = adelantado."""
    out = {}
    for ent in doc.get("entity") or []:
        tu = ent.get("tripUpdate") or {}
        trip_id = (tu.get("trip") or {}).get("tripId")
        if not trip_id:
            continue
        stops = tu.get("stopTimeUpdate") or []
        first = stops[0] if stops else {}
        when = first.get("arrival") or first.get("departure") or {}
        delay = tu.get("delay", when.get("delay"))
        out[trip_id] = {
            "delay_s": int(delay) if isinstance(delay, (int, float)) else None,
            "cancelled": (tu.get("trip") or {}).get("scheduleRelationship") == "CANCELED",
            "next_stop_id": first.get("stopId"),
            "next_stop_at": _stamp(when.get("time"), None) if when.get("time") is not None else None,
        }
    return out


def build_trains(positions: list[dict], delays: dict[str, dict], static: dict[str, Any]) -> list[dict]:
    """Une posición, retraso y nombres del GTFS estático. `static` = {"stops": {id: [nombre, lat, lon]},
    "trips": {trip_id: [línea/servicio, nº comercial]}} (puede venir vacío: se degrada a ids)."""
    stops = static.get("stops") or {}
    trips = static.get("trips") or {}
    trains = []
    for p in positions:
        number = p["number"] if p["product"] == "larga_distancia" else None
        d = delays.get(p["trip_id"]) or {}
        trip = trips.get(p["trip_id"]) or []
        line = (cercanias_line(p["trip_id"]) if p["product"] == "cercanias"
                else (trip[0] if trip else None) if p["product"] == "larga_distancia" else None)
        stop = stops.get(p["stop_id"]) or []
        nxt = stops.get(d.get("next_stop_id")) or []
        trains.append({
            **p,
            "line": line,
            # Un viaje de ayer ya no está en el GTFS estático: en AV/LD el número del vehículo es el del tren
            "commercial_number": (trip[1] if len(trip) > 1 else None) or number,
            "stop_name": stop[0] if stop else None,
            "delay_s": d.get("delay_s"),
            "cancelled": bool(d.get("cancelled")),
            "next_stop_id": d.get("next_stop_id"),
            "next_stop_name": nxt[0] if nxt else None,
            "next_stop_at": d.get("next_stop_at"),
        })
    return trains


def percentile(values: list[float], q: float) -> float | None:
    """Percentil por interpolación lineal; None si no hay valores."""
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo), 1)


def in_box(item: dict, box: tuple[float, float, float, float]) -> bool:
    w, s, e, n = box
    return s <= item["lat"] <= n and w <= item["lon"] <= e

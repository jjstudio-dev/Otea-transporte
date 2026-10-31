"""Lectura compacta del GTFS estático de Renfe. Puro (recibe los bytes del zip), sin E/S de red.

Los ficheros de Renfe traen los campos rellenados con espacios y algún carácter de sustitución (U+FFFD) en
nombres con ñ o acentos (es un defecto de origen, no de la lectura). stop_times.txt (290 MB en Cercanías) no se lee.
De trips.txt solo se guarda el AV/LD: en Cercanías la línea sale del propio id del viaje.
"""

import csv
import io
import re
import zipfile
from datetime import date, timedelta


def _rows(zf: zipfile.ZipFile, name: str):
    if name not in zf.namelist():
        return
    text = io.TextIOWrapper(zf.open(name), encoding="utf-8-sig", errors="replace", newline="")
    for row in csv.DictReader(text):
        yield {(k or "").strip(): (v or "").strip() for k, v in row.items()}


def _num(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def _trip_date(trip_id: str) -> date | None:
    m = re.search(r"(\d{4}-\d{2}-\d{2})$", trip_id)
    return date.fromisoformat(m.group(1)) if m else None


def parse_static(data: bytes, *, with_trips: bool, today: date, window_days: int = 2) -> dict:
    """Paradas {id: [nombre, lat, lon]} y, para AV/LD, viajes {trip_id: [servicio, nº comercial]} de ±window_days."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    stops = {}
    for r in _rows(zf, "stops.txt"):
        lat, lon = _num(r.get("stop_lat", "")), _num(r.get("stop_lon", ""))
        if r.get("stop_id") and lat is not None and lon is not None:
            stops[r["stop_id"]] = [r.get("stop_name", ""), lat, lon]
    trips = {}
    if with_trips:
        routes = {r["route_id"]: r.get("route_short_name") or r.get("route_long_name") or None
                  for r in _rows(zf, "routes.txt")}
        lo, hi = today - timedelta(days=window_days), today + timedelta(days=window_days)
        for r in _rows(zf, "trips.txt"):
            day = _trip_date(r["trip_id"])
            if day is None or lo <= day <= hi:
                trips[r["trip_id"]] = [routes.get(r["route_id"]), r.get("trip_short_name") or None]
    return {"stops": stops, "trips": trips}

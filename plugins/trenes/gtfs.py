"""Lectura compacta del GTFS estático de Renfe. Puro (recibe los bytes del zip), sin E/S de red.

Los ficheros de Renfe traen los campos rellenados con espacios y algún carácter de sustitución (U+FFFD) en
nombres con ñ o acentos (es un defecto de origen, no de la lectura). stop_times.txt (290 MB en Cercanías) no se lee.
shapes.txt (4 MB, solo Cercanías: el de larga distancia no lo trae) se simplifica a ~20 m para la capa de líneas.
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


def _simplify(pts: list[list[float]], tol_deg: float) -> list[list[float]]:
    """Ramer-Douglas-Peucker iterativo (sin recursión: hay trazados de miles de puntos). Tolerancia en grados."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ay, ax), (by, bx) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        norm = dx * dx + dy * dy
        far, far_i = 0.0, -1
        for i in range(a + 1, b):
            py, px = pts[i]
            if norm == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / norm))
                d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d > far:
                far, far_i = d, i
        if far_i >= 0 and far > tol_deg * tol_deg:
            keep[far_i] = True
            stack += [(a, far_i), (far_i, b)]
    return [p for p, k in zip(pts, keep, strict=True) if k]


def parse_shapes(zf: zipfile.ZipFile, tol_deg: float = 0.0002) -> dict:
    """Trazados de líneas de Cercanías: {shape_id: {line, nucleus, color, pts}}, simplificados (~20 m).

    El id de forma es «<núcleo>_<línea>» (10_C1); el color sale de routes.txt para ese núcleo y esa línea.
    """
    colors: dict[tuple[str, str], str] = {}
    for r in _rows(zf, "routes.txt"):
        if r.get("route_id") and r.get("route_short_name") and r.get("route_color"):
            colors[(r["route_id"][:2], r["route_short_name"])] = r["route_color"]
    raw: dict[str, list[tuple[int, float, float]]] = {}
    for r in _rows(zf, "shapes.txt"):
        lat, lon = _num(r.get("shape_pt_lat", "")), _num(r.get("shape_pt_lon", ""))
        seq = _num(r.get("shape_pt_sequence", ""))
        if r.get("shape_id") and None not in (lat, lon, seq):
            raw.setdefault(r["shape_id"], []).append((int(seq), lat, lon))
    out = {}
    for sid, pts in raw.items():
        nucleus, _, line = sid.partition("_")
        ordered = [[lat, lon] for _, lat, lon in sorted(pts)]
        out[sid] = {"line": line, "nucleus": nucleus, "color": colors.get((nucleus, line)),
                    "pts": [[round(a, 5), round(b, 5)] for a, b in _simplify(ordered, tol_deg)]}
    return out


def parse_static(data: bytes, *, with_trips: bool, today: date, window_days: int = 2,
                 with_shapes: bool = False) -> dict:
    """Paradas {id: [nombre, lat, lon]}, trazados de línea (opcional) y, en AV/LD, viajes de ±window_days."""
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
    return {"stops": stops, "trips": trips, "shapes": parse_shapes(zf) if with_shapes else {}}

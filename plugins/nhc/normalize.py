"""Normalización pura del NHC (sin E/S): CurrentStorms.json, KMZ del cono y de la trayectoria, y acercamiento.

Los KMZ son un zip con un KML. El cono es un Polygon. Los puntos de la trayectoria llevan la hora en la
descripción y en hora local del centro emisor ("8:00 AM EDT August 22, 2023"): se pasa a UTC con la tabla de
abreviaturas que usan el NHC y el CPHC.
"""

import io
import math
import re
import zipfile
from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree

from dash_core.sdk import Event, norm_iso

SOURCE = "nhc"
KNOT = 0.514444
MAX_KML_BYTES = 5_000_000          # tope del KML descomprimido (un cono real pesa < 100 kB)
MAX_CONE_POINTS = 240
CLASSIFICATION = {"HU": "huracán", "TS": "tormenta tropical", "TD": "depresión tropical",
                  "STS": "tormenta subtropical", "SD": "depresión subtropical",
                  "PTC": "ciclón postropical potencial", "PC": "ciclón postropical"}
# Abreviaturas de hora local de los avisos del NHC y del CPHC -> desfase respecto a UTC (horas)
TZ_OFFSETS = {"UTC": 0, "GMT": 0, "AST": -4, "ADT": -3, "EST": -5, "EDT": -4, "CST": -6, "CDT": -5,
              "MST": -7, "MDT": -6, "PST": -8, "PDT": -7, "HST": -10, "CHST": 10, "SST": -11}
_VALID = re.compile(r"Valid at:\s*(\d{1,2}):(\d{2})\s*(AM|PM)\s+([A-Za-z]{2,4})\s+([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})")
_WIND = re.compile(r"Maximum Wind:\s*(\d+)\s*knots")
_TAU = re.compile(r"(\d+)\s*hr Forecast")


def _num(value) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def storm_event(item: dict, cone: dict | None = None, track: list[dict] | None = None) -> Event:
    code = item.get("classification")
    props = {"classification": CLASSIFICATION.get(code, code), "code": code, "basin_bin": item.get("binNumber"),
             "pressure_hpa": item.get("pressure"), "movement_dir_deg": item.get("movementDir"),
             "movement_speed_ms": None if _num(item.get("movementSpeed")) is None
             else round(_num(item["movementSpeed"]) * 0.44704, 2),        # mph -> m/s
             "advisory": (item.get("publicAdvisory") or {}).get("advNum"),
             "cone_kmz": (item.get("trackCone") or {}).get("kmzFile"), "cone": cone, "track": track or []}
    wind = _num(item.get("intensity"))
    updated = norm_iso(item["lastUpdate"]) if item.get("lastUpdate") else None
    return Event(SOURCE, item["id"], "tropical_cyclone", updated, lat=_num(item.get("latitudeNumeric")),
                 lon=_num(item.get("longitudeNumeric")), title=f"{item.get('name')} ({code})",
                 magnitude=None if wind is None else wind * KNOT, magnitude_unit="m/s", updated_at=updated,
                 url=(item.get("publicAdvisory") or {}).get("url"), properties=props)


def _kml(data: bytes) -> ElementTree.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        info = next(i for i in z.infolist() if i.filename.lower().endswith(".kml"))
        if info.file_size > MAX_KML_BYTES:
            raise ValueError(f"KML demasiado grande: {info.file_size} bytes")
        return ElementTree.fromstring(z.read(info))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _coords(text: str) -> list[tuple[float, float]]:
    out = []
    for chunk in text.split():
        lon, lat, *_ = chunk.split(",")
        out.append((round(float(lon), 4), round(float(lat), 4)))
    return out


def parse_cone(data: bytes) -> dict | None:
    """KMZ del cono -> GeoJSON Polygon (anillo exterior, simplificado a MAX_CONE_POINTS)."""
    root = _kml(data)
    for el in root.iter():
        if _local(el.tag) == "outerBoundaryIs":
            ring = next((_coords(c.text or "") for c in el.iter() if _local(c.tag) == "coordinates"), [])
            if len(ring) < 4:
                continue
            step = max(1, math.ceil(len(ring) / MAX_CONE_POINTS))
            simple = ring[::step]
            if simple[-1] != ring[0]:
                simple.append(ring[0])
            return {"type": "Polygon", "coordinates": [[list(p) for p in simple]]}
    return None


def _valid_utc(text: str) -> str | None:
    m = _VALID.search(text)
    if not m:
        return None
    hh, mm, ampm, tz, month, day, year = m.groups()
    offset = TZ_OFFSETS.get(tz.upper())
    if offset is None:
        return None
    hour = int(hh) % 12 + (12 if ampm == "PM" else 0)
    local = datetime.strptime(f"{year} {month} {day} {hour}:{mm}", "%Y %B %d %H:%M")
    return (local - timedelta(hours=offset)).replace(tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_track(data: bytes) -> list[dict]:
    """KMZ de la trayectoria -> [{t, lat, lon, wind_ms, tau_h}] del aviso actual a +120 h, en orden."""
    root = _kml(data)
    out = []
    for pm in root.iter():
        if _local(pm.tag) != "Placemark":
            continue
        point = next((c for c in pm.iter() if _local(c.tag) == "Point"), None)
        desc = next((c.text or "" for c in pm.iter() if _local(c.tag) == "description"), "")
        if point is None:
            continue
        coords = next((_coords(c.text or "") for c in point.iter() if _local(c.tag) == "coordinates"), [])
        t = _valid_utc(desc)
        if not coords or t is None:
            continue
        wind, tau = _WIND.search(desc), _TAU.search(desc)
        out.append({"t": t, "lon": coords[0][0], "lat": coords[0][1],
                    "wind_ms": round(int(wind.group(1)) * KNOT, 1) if wind else None,
                    "tau_h": int(tau.group(1)) if tau else 0})
    return sorted(out, key=lambda p: p["t"])


# ------------------------------------------------------------------ acercamiento a una ubicación
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1.0, a)))


def in_polygon(lat: float, lon: float, polygon: dict | None) -> bool:
    if not polygon:
        return False
    ring = polygon["coordinates"][0]
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _parse(t: str) -> datetime:
    return datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def approach(track: list[dict], cone: dict | None, lat: float, lon: float, *, step_min: int = 30) -> dict | None:
    """Punto de la trayectoria prevista más cercano a (lat, lon), interpolando cada `step_min` minutos."""
    if not track:
        return None
    best = None
    pts = [(_parse(p["t"]), p["lat"], p["lon"]) for p in track]
    for (t1, la1, lo1), (t2, la2, lo2) in zip(pts, pts[1:] or pts, strict=False):
        n = max(1, int((t2 - t1).total_seconds() // (step_min * 60)))
        for i in range(n + 1):
            f = i / n
            la, lo = la1 + (la2 - la1) * f, lo1 + (lo2 - lo1) * f
            d = haversine_km(lat, lon, la, lo)
            if best is None or d < best[0]:
                best = (d, t1 + (t2 - t1) * f, la, lo)
    d, t, la, lo = best
    return {"distance_km": round(d, 1), "at": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "lat": round(la, 3),
            "lon": round(lo, 3), "inside_cone": in_polygon(lat, lon, cone),
            "now_km": round(haversine_km(lat, lon, track[0]["lat"], track[0]["lon"]), 1)}

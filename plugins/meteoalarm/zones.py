"""Zonas de aviso EMMA_ID de España (las mismas que pinta la web, `web/zonas_emma_es.json`). Puro, sin E/S salvo
leer ese fichero una vez."""

import json
from functools import lru_cache
from pathlib import Path

ZONES_FILE = Path(__file__).parent / "web" / "zonas_emma_es.json"


@lru_cache(maxsize=1)
def zones() -> dict[str, dict]:
    """{EMMA_ID: {"name", "rings": [[[lon, lat], …], …]}} (solo el anillo exterior de cada polígono)."""
    fc = json.loads(ZONES_FILE.read_text(encoding="utf-8"))
    out = {}
    for f in fc["features"]:
        g = f["geometry"]
        rings = [g["coordinates"][0]] if g["type"] == "Polygon" else [p[0] for p in g["coordinates"]]
        out[f["properties"]["code"]] = {"name": f["properties"]["name"], "rings": rings}
    return out


def inside(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Punto dentro de un anillo (ray casting), igual que la web."""
    ok = False
    j = len(ring) - 1
    for i in range(len(ring)):
        (xi, yi), (xj, yj) = ring[i][:2], ring[j][:2]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            ok = not ok
        j = i
    return ok


def zone_of(lat: float, lon: float) -> str | None:
    """EMMA_ID de la zona que contiene el punto, o None (fuera de España o en el mar)."""
    for code, z in zones().items():
        if any(inside(lon, lat, ring) for ring in z["rings"]):
            return code
    return None

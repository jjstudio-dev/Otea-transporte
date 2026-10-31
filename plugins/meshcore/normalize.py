"""Normalización pura del addon meshcore: nodos de la red MeshCore (map.meshcore.io) dentro de España.

El feed (`/api/v1/nodes`) es una lista JSON con todos los nodos del mundo que alguien subió al mapa. Cada uno trae
`public_key`, `type` (1 cliente, 2 repetidor, 3 sala, 4 sensor), `adv_name`, `adv_lat`, `adv_lon`, `last_advert` y
`params` de radio (`freq` MHz, `sf`, `bw` kHz, `cr`). Sin E/S: el plugin descarga y esto filtra y da forma.
"""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

KINDS = {1: "client", 2: "repeater", 3: "room", 4: "sensor"}
INFRA = {"repeater", "room", "sensor"}          # nodos fijos de la red; los clientes son personas con su móvil
DATA = Path(__file__).parent / "data" / "espana.json"
_EDGE = 0.02                                     # ~2 km: la costa del contorno está simplificada


def _ring_bbox(ring: list) -> tuple[float, float, float, float]:
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _in_ring(x: float, y: float, ring: list) -> bool:
    inside = False
    j = len(ring) - 1
    for i, (xi, yi) in enumerate(ring):
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


class Spain:
    """Contorno de España (península, Baleares, Canarias, Ceuta y Melilla) para decidir si un nodo es «del país»."""

    def __init__(self, rings: list[list]):
        self.rings = [(_ring_bbox(r), r) for r in rings]

    @classmethod
    def load(cls) -> "Spain":
        return cls(json.loads(DATA.read_text(encoding="utf-8"))["rings"])

    def _inside(self, lon: float, lat: float) -> bool:
        return any(b[0] <= lon <= b[2] and b[1] <= lat <= b[3] and _in_ring(lon, lat, r) for b, r in self.rings)

    def contains(self, lat: float, lon: float) -> bool:
        return self._inside(lon, lat) or any(
            self._inside(lon + dx, lat + dy) for dx, dy in ((_EDGE, 0), (-_EDGE, 0), (0, _EDGE), (0, -_EDGE)))


def short_id(public_key: str) -> str:
    return public_key[:12]


def node_row(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Un nodo del feed → fila normalizada, o None si no se puede situar."""
    lat, lon, key = raw.get("adv_lat"), raw.get("adv_lon"), raw.get("public_key")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not key:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    p = raw.get("params") or {}
    return {
        "id": short_id(key), "public_key": key, "name": (raw.get("adv_name") or "").strip() or None,
        "kind": KINDS.get(raw.get("type"), "unknown"), "lat": round(lat, 5), "lon": round(lon, 5),
        "last_advert": raw.get("last_advert"),
        "radio": {"freq_mhz": p.get("freq"), "sf": p.get("sf"), "bw_khz": p.get("bw"), "cr": p.get("cr")},
    }


def spanish_nodes(feed: list[dict], spain: Spain, now: datetime, max_age_days: int) -> list[dict]:
    """Nodos del feed dentro de España con aviso en los últimos `max_age_days` días (0 = sin límite)."""
    limit = (now - timedelta(days=max_age_days)).strftime("%Y-%m-%dT%H:%M:%S") if max_age_days else None
    out, seen = [], set()
    for raw in feed:
        row = node_row(raw)
        if row is None or row["id"] in seen or not spain.contains(row["lat"], row["lon"]):
            continue
        if limit and (row["last_advert"] or "") < limit:
            continue
        seen.add(row["id"])
        out.append(row)
    out.sort(key=lambda n: (n["kind"], n["name"] or "", n["id"]))
    return out


def public_view(row: dict[str, Any], *, limited: bool) -> dict[str, Any]:
    """Edición completa: todo. Edición limitada (Pages): sin clave pública, sin parámetros de radio y con un
    identificador que no permite volver a la clave."""
    if not limited:
        return row
    digest = hashlib.sha256(row["public_key"].encode()).hexdigest()[:10]
    return {"id": digest, "name": row["name"], "kind": row["kind"], "lat": row["lat"], "lon": row["lon"],
            "last_advert": row["last_advert"]}

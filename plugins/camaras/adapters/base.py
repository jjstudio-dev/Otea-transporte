"""Contrato común de los adaptadores de cámaras (sin E/S propia: la red la hace `fetch` con el cliente del plugin).

Cada adaptador es un módulo de `adapters/` con:
- `PROVIDER`: la ficha del proveedor (crédito, licencia, tipo, hosts, si va activo por defecto);
- `parse(content: bytes) -> list[dict]`: normalización pura de su catálogo;
- opcionalmente `async fetch(http) -> list[dict]`; por defecto se descarga `PROVIDER.catalog_url` y se llama a `parse`.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

IMAGE, LINK = "image", "link"
DATA = Path(__file__).parents[1] / "data"      # directorios de enlaces que viajan en el repositorio (sin red)


def read_data(name: str) -> bytes:
    return (DATA / name).read_bytes()


def data_cameras(content: bytes) -> list[dict[str, Any]]:
    return json.loads(content)["cameras"]


@dataclass(frozen=True)
class Provider:
    id: str  # prefijo de los ids de sus cámaras («dgt» → «dgt:176131») y clave del ajuste
    name: str
    credit: str  # texto de atribución que se muestra con cada imagen
    license: str
    link: str  # página del organismo o de sus condiciones
    hosts: tuple[str, ...]  # hosts que el plugin debe poder llamar (catálogo e imágenes)
    catalog_url: str | None = None
    kind: str = IMAGE  # IMAGE: se sirve la imagen por el proxy · LINK: solo se enlaza (YouTube, streams…)
    default_enabled: bool = True  # sin licencia abierta clara: False
    pages: bool = False  # publicable en Pages; solo con licencia abierta y tras decidirlo explícitamente
    license_url: str | None = None


def camera(provider: Provider, local_id: str, title: str, lat: float, lon: float, image_url: str | None,
           **extra: Any) -> dict[str, Any]:
    return {"id": f"{provider.id}:{local_id}", "provider": provider.id, "title": title, "lat": lat, "lon": lon,
            "kind": provider.kind, "image_url": image_url, "credit": provider.credit, "license": provider.license,
            "link": provider.link, **extra}


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def nearest(cams: list[dict], lat: float, lon: float, radius_km: float, limit: int) -> list[dict]:
    rows = [{**c, "distance_km": round(distance_km(lat, lon, c["lat"], c["lon"]), 1)} for c in cams]
    return sorted((r for r in rows if r["distance_km"] <= radius_km), key=lambda r: r["distance_km"])[:limit]


def sniff_image(data: bytes) -> str | None:
    """Tipo MIME por los primeros bytes: Madrid y Málaga sirven sus JPG como `text/html`."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None

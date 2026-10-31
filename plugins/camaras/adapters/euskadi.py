"""Adaptador Euskadi (tráfico): cámaras de la Diputación Foral de Bizkaia (bizkaimove), ~60 con imagen.

El catálogo de api.euskadi.eus lista 489 cámaras, pero solo las de bizkaimove dan imagen hoy: las de trafikoa
responden 404, las de Bilbao 404 y las de Vitoria una imagen «sin señal», así que se descartan. bizkaimove solo sirve
http (`plain_http_hosts`). Licencia por confirmar: desactivada por defecto y fuera de Pages. Coordenadas en
UTM ETRS89 (25830).
"""

import json
import math
from typing import Any

from .base import Provider, camera

PROVIDER = Provider(
    id="euskadi", name="Cámaras de tráfico de Euskadi (Bizkaia)",
    credit="Cámaras de tráfico · Diputación Foral de Bizkaia (bizkaimove) vía Open Data Euskadi",
    license="Open Data Euskadi (CC BY probable); condiciones de las imágenes por confirmar",
    link="https://www.bizkaimove.com/", hosts=("api.euskadi.eus", "www.bizkaimove.com"), default_enabled=False,
    catalog_url="https://api.euskadi.eus/traffic/v1.0/cameras")
_IMAGE_PREFIX = "http://www.bizkaimove.com/"
_MAX_PAGES = 40  # el catálogo tiene 25 páginas; tope por si la API devolviera un total absurdo

# Elipsoide GRS80 (ETRS89 coincide con WGS84 a escala de milímetros) y zona 30N de la proyección UTM
_A, _F = 6378137.0, 1 / 298.257222101
_K0, _E0, _LON0 = 0.9996, 500000.0, math.radians(-3.0)


def utm30_to_wgs84(easting: float, northing: float) -> tuple[float, float]:
    """UTM huso 30 N (ETRS89, EPSG:25830) → (lat, lon) en grados, con la serie de Krüger; sin dependencias."""
    n = _F / (2 - _F)
    big_a = _A / (1 + n) * (1 + n**2 / 4 + n**4 / 64)
    beta = (n / 2 - 2 * n**2 / 3 + 37 * n**3 / 96, n**2 / 48 + n**3 / 15, 17 * n**3 / 480)
    delta = (2 * n - 2 * n**2 / 3 - 2 * n**3, 7 * n**2 / 3 - 8 * n**3 / 5, 56 * n**3 / 15)
    xi, eta = northing / (_K0 * big_a), (easting - _E0) / (_K0 * big_a)
    xi_p = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(beta, 1))
    eta_p = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(beta, 1))
    chi = math.asin(math.sin(xi_p) / math.cosh(eta_p))
    lat = chi + sum(d * math.sin(2 * j * chi) for j, d in enumerate(delta, 1))
    lon = _LON0 + math.atan2(math.sinh(eta_p), math.cos(xi_p))
    return math.degrees(lat), math.degrees(lon)


def decode(content: bytes) -> dict[str, Any]:
    """La API declara application/json sin charset y sirve ISO-8859-1 (tildes): UTF-8 si vale, si no latin-1."""
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    return json.loads(text)


def parse(content: bytes) -> list[dict[str, Any]]:
    out = []
    for c in decode(content).get("cameras") or []:
        url = c.get("urlImage") or ""
        if not url.startswith(_IMAGE_PREFIX) or c.get("cameraId") is None:
            continue
        try:
            lat, lon = utm30_to_wgs84(float(c["longitude"]), float(c["latitude"]))  # la API los llama al revés
        except (KeyError, TypeError, ValueError):
            continue
        out.append(camera(PROVIDER, str(c["cameraId"]), (c.get("cameraName") or str(c["cameraId"])).strip(),
                          round(lat, 6), round(lon, 6), url, road=c.get("road"), kilometer=c.get("kilometer")))
    return out


async def fetch(http) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    page, pages = 1, 1
    while page <= min(pages, _MAX_PAGES):
        resp = await http.get(PROVIDER.catalog_url, params={"_page": page})
        resp.raise_for_status()
        pages = int(decode(resp.content).get("totalPages") or 1)
        out += parse(resp.content)
        page += 1
    return out

"""Adaptador Turisme Comunitat Valenciana: 63 webcams de puertos, playas y ciudades, solo con enlace oficial.

El directorio (`data/turisme_cv.json`) lo genera `tools/camaras_turisme_cv.py` desde el sitemap de la web. No se copia
imagen ni vídeo. Cada ficha trae su posición real (`coordX`/`coordY`, WGS84); si falta, la del municipio (`approx`).
"""

import html
import re

from .base import LINK, Provider, camera, data_cameras, read_data

PROVIDER = Provider(
    id="turisme_cv", name="Webcams de Turisme Comunitat Valenciana",
    credit="Turisme Comunitat Valenciana (solo enlace a su web; el vídeo es de quien lo emite)",
    license="Enlaces a la web de Turisme Comunitat Valenciana", link="https://www.comunitatvalenciana.com/es/webcams",
    hosts=(), kind=LINK, default_enabled=True, pages=True)

_LOC = re.compile(r"<loc>([^<]*/es/[^<]*/webcams/[^<]+)</loc>")
_TITLE = re.compile(r"<title>\s*([^<]+?)\s*(?:- Comunitat Valenciana)?\s*</title>", re.I)
_PORT = re.compile(r"puerto|\bport\b|portus|maritimo|marítimo|club-nautico|club náutico", re.I)
_AIRPORT = re.compile(r"airport|aeropuerto", re.I)
_BEACH = re.compile(r"playa|platja|vela|patacona|fossa|arenas|saler|levante|la-marina", re.I)


def parse_sitemap(xml: str) -> list[str]:
    """URLs de las páginas de webcam de un sitemap de Turisme CV, sin duplicados y ordenadas."""
    return sorted(set(_LOC.findall(xml)))


def parse_title(page: str) -> str:
    m = _TITLE.search(page)
    return html.unescape(m.group(1)).strip() if m else ""


_COORD = {axis: re.compile(rf'id="coord{axis}"[^>]*value="([^"]*)"', re.I) for axis in "XY"}
# Comunitat Valenciana (con margen): descarta ceros, ejes cambiados o un "null" de la ficha
_BBOX = (-1.6, 37.7, 0.8, 40.9)


def parse_coords(page: str) -> tuple[float, float] | None:
    """(lat, lon) de la ficha de una webcam, o None si falta o cae fuera de la Comunitat Valenciana."""
    try:
        lon, lat = (float(_COORD[a].search(page).group(1)) for a in "XY")
    except (AttributeError, ValueError):
        return None
    return (round(lat, 6), round(lon, 6)) if _BBOX[0] <= lon <= _BBOX[2] and _BBOX[1] <= lat <= _BBOX[3] else None


def kind_of(slug: str, title: str) -> str:
    """puerto / playa / aeropuerto / ciudad, según el nombre de la webcam."""
    text = f"{slug} {title}"
    if _AIRPORT.search(text):
        return "aeropuerto"
    if _PORT.search(text):
        return "puerto"
    return "playa" if _BEACH.search(text) else "ciudad"


def parse(content: bytes) -> list[dict]:
    return [camera(PROVIDER, c["id"].removeprefix("cv-"), c["name"], c["lat"], c["lon"], None, link=c["url"],
                   category=c["kind"], province=c.get("province"), approx=c.get("approx", True))
            for c in data_cameras(content)]


async def fetch(http=None) -> list[dict]:
    return parse(read_data("turisme_cv.json"))

"""Adaptador Cantur (Cantabria): 6 webcams de montaña y estaciones, solo con enlace a su página oficial.

Cantur es la sociedad pública de turismo del Gobierno de Cantabria (cantur.com/webcams). El directorio
(`data/cantur.json`) lo genera `tools/camaras_cantur.py`; la web no da coordenadas, así que se geolocaliza el nombre de
cada cámara con Nominatim (`approx`). No se copia imagen ni vídeo.
"""

import html
import re

from .base import LINK, Provider, camera, data_cameras, read_data

PROVIDER = Provider(
    id="cantur", name="Webcams de Cantur (Cantabria)",
    credit="Cantur · Gobierno de Cantabria (solo enlace a su web; el vídeo es de quien lo emite)",
    license="Enlaces a la web de Cantur", link="https://cantur.com/webcams/", hosts=(), kind=LINK,
    default_enabled=True, pages=True)

_SLUG = re.compile(r"https://cantur\.com/webcam/([a-z0-9-]+)/")
_TITLE = re.compile(r"<title>\s*([^<]+?)\s*(?:- Cantur)?\s*</title>", re.I)


def parse_listing(page: str) -> list[str]:
    """Identificadores (slugs) de las páginas de webcam de https://cantur.com/webcams/."""
    return sorted(set(_SLUG.findall(page)))


def parse_title(page: str) -> str:
    m = _TITLE.search(page)
    return html.unescape(m.group(1)).strip() if m else ""


def parse(content: bytes) -> list[dict]:
    return [camera(PROVIDER, c["id"].removeprefix("cantur-"), c["name"], c["lat"], c["lon"], None, link=c["url"],
                   category="montaña", province="Cantabria", approx=True) for c in data_cameras(content)]


async def fetch(http=None) -> list[dict]:
    return parse(read_data("cantur.json"))

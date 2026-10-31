"""Adaptador OpenStreetMap: webcams de vista pública de España (`contact:webcam`), solo con enlace (ODbL).

El directorio (`data/osm_webcams.json`) lo genera `tools/camaras_osm.py` con una consulta a Overpass. Se descartan las
cámaras de carretera (las dan sus proveedores propios), las IP sueltas y los duplicados. No se copia imagen ni vídeo.
"""

import re
from typing import Any
from urllib.parse import urlparse

from .base import LINK, Provider, camera, data_cameras, read_data
from .turisme_cv import kind_of

PROVIDER = Provider(
    id="osm_webcams", name="Webcams de OpenStreetMap",
    credit="© colaboradores de OpenStreetMap (solo enlace; la imagen es de quien la emite)", license="ODbL 1.0",
    link="https://www.openstreetmap.org/copyright", hosts=(), kind=LINK, default_enabled=True, pages=True)

# Cámaras de carretera o de ejemplo que ya cubren otros proveedores o que no son una vista pública
_SKIP_HOSTS = ("informo.madrid.es", "etraffic.dgt.es", "dgt.es", "movilidadgranada.com", "static.tp-link.com",
               "web.archive.org", "mct.gencat.cat", "trafikoa.euskadi.eus", "administracionelectronica.navarra.es")
_IP_HOST = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def from_osm(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Overpass (`contact:webcam`) -> webcams de vista pública con su enlace; sin tráfico, IP sueltas ni duplicados."""
    out, seen = [], set()
    for el in elements:
        tags = el.get("tags") or {}
        url = (tags.get("contact:webcam") or "").strip()
        parsed = urlparse(url)
        host = (parsed.hostname or "").removeprefix("www.")
        center = el.get("center") or {}
        lat, lon = el.get("lat", center.get("lat")), el.get("lon", center.get("lon"))
        if (parsed.scheme not in ("http", "https") or not host or _IP_HOST.match(host) or url in seen
                or tags.get("surveillance:zone") == "traffic" or host.endswith(_SKIP_HOSTS)
                or lat is None or lon is None):
            continue
        seen.add(url)
        name = (tags.get("name") or "").strip() or f"Webcam ({host})"
        kind = "playa" if tags.get("surveillance:zone") == "beach" else kind_of(url, name)
        if kind == "ciudad" and tags.get("surveillance:zone") not in ("town", "area"):
            kind = "otra"
        out.append({"id": f"osm-{el.get('type', 'n')[0]}{el['id']}", "name": name, "kind": kind,
                    "lat": round(lat, 5), "lon": round(lon, 5), "approx": False, "url": url,
                    "source": "osm", "host": host})
    return sorted(out, key=lambda c: c["id"])


def parse(content: bytes) -> list[dict]:
    return [camera(PROVIDER, c["id"].removeprefix("osm-"), c["name"], c["lat"], c["lon"], None, link=c["url"],
                   category=c["kind"], province=c.get("province"), approx=False, host=c["host"])
            for c in data_cameras(content)]


async def fetch(http=None) -> list[dict]:
    return parse(read_data("osm_webcams.json"))

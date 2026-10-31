"""Adaptador Ayuntamiento de Valencia: ~680 cámaras de tráfico (capa ArcGIS abierta, solo ubicaciones).

El visor oficial solo da vídeo (WebSocket) y su aviso prohíbe reproducir o ceder las imágenes en otras webs: no se
sirve imagen, solo el enlace al visor de cada cámara. Desactivada por defecto y fuera de Pages.
"""

import json
from typing import Any

from .base import LINK, Provider, camera

PROVIDER = Provider(
    id="valencia", name="Cámaras de tráfico de Valencia", credit="Cámaras de tráfico · Ayuntamiento de València",
    license="Ubicaciones: datos abiertos del Ayuntamiento; imágenes: reproducción prohibida (solo enlace al visor)",
    link="https://camaras.valencia.es/camaras/", hosts=("geoportal.valencia.es",), kind=LINK, default_enabled=False,
    catalog_url=("https://geoportal.valencia.es/server/rest/services/OPENDATA/Trafico/MapServer/190/query"
                 "?where=1%3D1&outFields=idcamara,tipocamara,descripcio,url&outSR=4326&f=json"))


def parse(content: bytes) -> list[dict[str, Any]]:
    out, seen = [], set()
    for f in json.loads(content).get("features") or []:
        a, g = f.get("attributes") or {}, f.get("geometry") or {}
        cid = (a.get("idcamara") or "").strip()
        if not cid or cid in seen or g.get("x") is None or g.get("y") is None:
            continue
        seen.add(cid)
        url = (a.get("url") or "").strip()
        out.append(camera(PROVIDER, cid, (a.get("descripcio") or cid).strip(), float(g["y"]), float(g["x"]), None,
                          link=url if url.startswith("https://") else PROVIDER.link, camera_type=a.get("tipocamara")))
    return out

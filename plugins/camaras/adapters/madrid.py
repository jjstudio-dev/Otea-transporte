"""Adaptador Ayuntamiento de Madrid (Informo): ~357 cámaras de tráfico en un KML (CC BY, datos.madrid.es)."""

import xml.etree.ElementTree as ET
from typing import Any

from .base import Provider, camera

PROVIDER = Provider(
    id="madrid", name="Cámaras de tráfico de Madrid", credit="Cámaras de tráfico · Ayuntamiento de Madrid (Informo)",
    license="CC BY 4.0", license_url="https://creativecommons.org/licenses/by/4.0/deed.es",
    link="https://datos.madrid.es/portal/site/egob", hosts=("informo.madrid.es",),
    catalog_url="https://informo.madrid.es/informo/tmadrid/CCTV.kml")
_K = "{http://earth.google.com/kml/2.2}"


def parse(content: bytes) -> list[dict[str, Any]]:
    out = []
    for pm in ET.fromstring(content.lstrip(b"\xef\xbb\xbf")).iter(f"{_K}Placemark"):
        data = {d.get("name"): (d.findtext(f"{_K}Value") or "").strip() for d in pm.iter(f"{_K}Data")}
        coords = (pm.findtext(f".//{_K}coordinates") or "").strip().split(",")
        num = data.get("Numero")
        if not num or len(coords) < 2:
            continue
        # Las imágenes viven en /cameras/Camara{N}.jpg; el KML las repite con un ?v= que no hace falta
        out.append(camera(PROVIDER, num, (data.get("Nombre") or num).title(), float(coords[1]), float(coords[0]),
                          f"https://informo.madrid.es/cameras/Camara{num}.jpg"))
    return out

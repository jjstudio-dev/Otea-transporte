"""Adaptador Ayuntamiento de Málaga: ~145 cámaras de tráfico en GeoJSON (CC BY 4.0, datosabiertos.malaga.eu)."""

import json
from typing import Any

from .base import Provider, camera

PROVIDER = Provider(
    id="malaga", name="Cámaras de tráfico de Málaga", credit="Cámaras de tráfico · Ayuntamiento de Málaga",
    license="CC BY 4.0", license_url="https://creativecommons.org/licenses/by/4.0/deed.es",
    link="https://datosabiertos.malaga.eu/dataset/camaras-de-trafico",
    hosts=("datosabiertos.malaga.eu", "ctraficomovilidad.malaga.eu"),
    catalog_url="https://datosabiertos.malaga.eu/recursos/transporte/trafico/da_camarasTrafico-4326.geojson")


def parse(content: bytes) -> list[dict[str, Any]]:
    out = []
    for f in json.loads(content).get("features") or []:
        p, coords = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
        url = p.get("URLIMAGEN")
        if not (url and p.get("ID") is not None and len(coords) >= 2 and url.startswith("https://")):
            continue
        out.append(camera(PROVIDER, str(p["ID"]), (p.get("DESCRIPCION") or p.get("NOMBRE") or "").strip(),
                          float(coords[1]), float(coords[0]), url, address=(p.get("DIRECCION") or "").strip() or None))
    return out

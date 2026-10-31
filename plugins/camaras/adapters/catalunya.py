"""Adaptador Servei Català de Trànsit: ~100 cámaras de la Generalitat (WFS abierto en gencat.cat/transit/opendata).

Licencia de reutilización sin confirmar: desactivada por defecto, con crédito y enlace, y fuera de Pages. Las imágenes
(GIF) redirigen de https a http, de ahí `plain_http_hosts`. El catálogo mezcla otros organismos (Andorra,
Barcelona, Terrassa) con licencias propias: solo se toman las del SCT.
"""

import xml.etree.ElementTree as ET
from typing import Any

from .base import Provider, camera

PROVIDER = Provider(
    id="catalunya", name="Servei Català de Trànsit",
    credit="Càmeres de trànsit · Servei Català de Trànsit (Generalitat)",
    license="Dades obertes de la Generalitat; condiciones de reutilización por confirmar",
    link="https://web.gencat.cat/ca/tramits/tramits-temes/Transit-i-seguretat-viaria/",
    hosts=("www.gencat.cat", "mct.gencat.cat"),
    catalog_url="https://www.gencat.cat/transit/opendata/cameres.xml", default_enabled=False)
_CITE = "{http://www.opengeospatial.net/cite}"
_GML = "{http://www.opengis.net/gml}"


def parse(content: bytes) -> list[dict[str, Any]]:
    out, seen = [], set()
    for f in ET.fromstring(content).iter(f"{_CITE}cameres"):
        link = (f.findtext(f"{_CITE}link") or "").strip()
        coords = (f.findtext(f".//{_GML}coordinates") or "").strip().split(",")
        if f.findtext(f"{_CITE}font") != "SCT" or "sctidcam=" not in link or len(coords) < 2:
            continue
        local = link.split("sctidcam=")[1].split("&")[0].rsplit(".", 1)[0]
        if local in seen:
            continue
        seen.add(local)
        road, town = (f.findtext(f"{_CITE}carretera") or "").strip(), (f.findtext(f"{_CITE}municipi") or "").strip()
        pk = (f.findtext(f"{_CITE}pk") or "").strip()
        title = " · ".join(x for x in (road, f"km {pk}" if pk else "", town.title()) if x)
        out.append(camera(PROVIDER, local, title or local, float(coords[1]), float(coords[0]),
                          link.replace("http://", "https://", 1), road=road or None))
    return out

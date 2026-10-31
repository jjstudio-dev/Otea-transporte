"""Adaptador DGT: catálogo DATEX II v3 `DevicePublication` del PAN (~1970 cámaras, sin key, CC BY)."""

import io
import xml.etree.ElementTree as ET
from typing import Any

from .base import Provider, camera

PROVIDER = Provider(
    id="dgt", name="Cámaras de tráfico (DGT)", credit="Cámaras de tráfico · Dirección General de Tráfico (DGT)",
    license="Reutilización de información del sector público (Ley 37/2007) · CC BY", link="https://infocar.dgt.es/etraffic/",
    hosts=("nap.dgt.es", "etraffic.dgt.es"),
    catalog_url="https://nap.dgt.es/datex2/v3/dgt/DevicePublication/camaras_datex2_v37.xml")

NS = {"ns2": "http://levelC/schema/3/faultAndStatus", "fse": "http://levelC/schema/3/faultAndStatusSpanishExtension",
      "loc": "http://levelC/schema/3/locationReferencing",
      "lse": "http://levelC/schema/3/locationReferencingSpanishExtension"}


def _txt(el: ET.Element, path: str) -> str | None:
    found = el.find(path, NS)
    return found.text.strip() if found is not None and found.text else None


def parse(xml: bytes) -> list[dict[str, Any]]:
    out = []
    for _, dev in ET.iterparse(io.BytesIO(xml), events=("end",)):
        if dev.tag != f"{{{NS['ns2']}}}device":
            continue
        url, lat, lon = _txt(dev, "fse:deviceUrl"), _txt(dev, ".//loc:latitude"), _txt(dev, ".//loc:longitude")
        if _txt(dev, "ns2:typeOfDevice") == "camera" and url and lat and lon and url.startswith("https://"):
            road = _txt(dev, ".//loc:roadName")
            km = _txt(dev, ".//lse:kilometerPoint")
            title = " · ".join(x for x in (road, f"km {km}" if km else None) if x)
            out.append(camera(PROVIDER, dev.get("id"), title, float(lat), float(lon), url, road=road, km=km,
                              province=_txt(dev, ".//lse:province"), destination=_txt(dev, ".//loc:roadDestination")))
        dev.clear()
    return out

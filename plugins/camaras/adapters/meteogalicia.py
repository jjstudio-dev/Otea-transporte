"""Adaptador MeteoGalicia: 34 cámaras de sus estaciones (JSON con la hora de la última imagen).

Términos sin confirmar (el aviso legal no se pudo leer el 23-10-2026): desactivada por defecto, con crédito y enlace,
y fuera de Pages hasta verificar la reutilización (Ley 18/2015).
"""

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from dash_core.sdk import iso

from .base import LINK, Provider, camera

PROVIDER = Provider(
    id="meteogalicia", name="Cámaras de MeteoGalicia", credit="Cámaras de MeteoGalicia (Xunta de Galicia)",
    license="Pendiente de confirmar el aviso legal (Ley 18/2015 de reutilización)",
    link="https://www.meteogalicia.gal/web/informacion-web/avisoLegal.action",
    hosts=("servizos.meteogalicia.gal", "www.meteogalicia.gal"), default_enabled=False, kind=LINK,
    catalog_url="https://servizos.meteogalicia.gal/mgrss/observacion/jsonCamaras.action")
_MADRID = ZoneInfo("Europe/Madrid")


def parse(content: bytes) -> list[dict[str, Any]]:
    out = []
    for c in json.loads(content).get("listaCamaras") or []:
        url, lat, lon = c.get("imaxeCamara"), c.get("lat"), c.get("lon")
        if not (url and lat is not None and lon is not None and url.startswith("https://")):
            continue
        seen = None
        if c.get("dataUltimaAct"):  # hora local de la estación, sin zona
            seen = iso(datetime.fromisoformat(c["dataUltimaAct"]).replace(tzinfo=_MADRID))
        name = c.get("nomeCamara") or c.get("concello") or str(c["identificador"])
        # `identificador` se repite (Ons, Cíes): la carpeta de la imagen sí es única
        out.append(camera(PROVIDER, url.rstrip("/").split("/")[-2], name, float(lat), float(lon), url, observed_at=seen,
                          province=c.get("provincia")))
    return out

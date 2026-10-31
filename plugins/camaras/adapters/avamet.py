"""Adaptador AVAMET meteoXarxa: 337 estaciones con webcam, solo con enlace a su ficha en vivo y a sus webcams.

El directorio (`data/avamet.json`) lo genera `tools/camaras_avamet.py` desde la página de webcams y la ficha de cada
estación. Solo se guardan hechos del directorio (identificador, nombre, comarca, altitud, coordenadas y número de
webcams) y los enlaces: no se copian lecturas ni imágenes, porque la web de AVAMET es CC BY-NC-ND 4.0.
"""

import html
import json
import re
from typing import Any

from .base import LINK, Provider, camera, read_data

SITE = "https://www.avamet.org"
PROVIDER = Provider(
    id="avamet", name="AVAMET · estaciones meteoXarxa con webcam",
    credit="AVAMET · meteoXarxa (solo enlace a su web; los datos y las webcams son de cada estación)",
    license="CC BY-NC-ND 4.0 (web de AVAMET): solo enlaces, sin copiar lecturas ni imágenes",
    link=f"{SITE}/mxo-webcams.php", hosts=(), kind=LINK, default_enabled=True, pages=True)
_ID = r"c\d\dm\d{3}e\d\d"
_BLOCK = re.compile(r'class="webcamEsta')
_DMS = re.compile(r"(\d+)&deg;\s*(\d+)'\s*([\d.]+)&quot;\s*([NS]),\s*(\d+)&deg;\s*(\d+)'\s*([\d.]+)&quot;\s*([EW])"
                  r"(?:\s*\((-?\d+)\s*m\))?")


def station_url(station_id: str) -> str:
    return f"{SITE}/mxo_i.php?id={station_id}"


def webcam_url(station_id: str) -> str:
    return f"{SITE}/mx-webcam.php?id={station_id}"


def parse_directory(page: str) -> list[dict[str, Any]]:
    """Página «MXO Webcams a temps real» → [{id, name, altitude_m, comarca, webcams}] (una por estación)."""
    out = []
    for block in _BLOCK.split(page)[1:]:
        sid = re.search(rf"mx-webcam\.php\?id=({_ID})", block)
        title = re.search(r"<h1>(.*?)</h1>", block, re.S)
        alt = re.search(r"\((-?\d+)\s*m\)", title.group(1)) if title else None
        if not sid or not title or not alt:
            continue
        # «Peníscola» + «Serra d'Irta/el Pebret»: el nombre es lo anterior al primer <span>, el resto es el paraje
        raw_base, _, raw_rest = title.group(1).partition("<span")
        base = html.unescape(raw_base).strip()
        rest = re.sub(r"<[^>]+>", " ", "<span" + raw_rest) if raw_rest else ""
        place = re.sub(r"\s+", " ", html.unescape(rest)).strip()
        place = re.sub(r"\(-?\d+\s*m\)", "", place).strip()
        name = f"{base} · {place}" if place else base
        comarca = re.search(r"<h2>(.*?)</h2>", block, re.S)
        out.append({"id": sid.group(1), "name": name, "altitude_m": int(alt.group(1)),
                    "comarca": html.unescape(comarca.group(1)).strip() if comarca else None,
                    "webcams": len(re.findall(r'alt="webcam \d"', block))})
    return out


def parse_station_page(page: str) -> dict[str, float | None] | None:
    """Ficha de una estación → {lat, lon, altitude_m} desde «39° 30' 3.79" N, 00° 21' 9.63" W (7 m)»."""
    m = _DMS.search(page)
    if not m:
        return None
    d1, m1, s1, ns, d2, m2, s2, ew, alt = m.groups()
    lat = int(d1) + int(m1) / 60 + float(s1) / 3600
    lon = int(d2) + int(m2) / 60 + float(s2) / 3600
    return {"lat": round(-lat if ns == "S" else lat, 5), "lon": round(-lon if ew == "W" else lon, 5),
            "altitude_m": int(alt) if alt is not None else None}


def parse(content: bytes) -> list[dict[str, Any]]:
    """Directorio guardado -> cámaras con enlace a las webcams de la estación y a su ficha en vivo."""
    return [camera(PROVIDER, s["id"], f"{s['name']} (estación AVAMET)", s["lat"], s["lon"], None,
                   link=webcam_url(s["id"]), category="tiempo", station_url=station_url(s["id"]),
                   altitude_m=s["altitude_m"], comarca=s.get("comarca"), webcams=s["webcams"])
            for s in json.loads(content)["stations"]]


async def fetch(http=None) -> list[dict[str, Any]]:
    return parse(read_data("avamet.json"))

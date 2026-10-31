"""Motor C-CAP: avisos CAP 1.2 (XML o JSON estilo Meteoalarm) → `Alert` canónico. Puro, sin E/S.

`parse_cap_xml` convierte el XML en el mismo diccionario que publica Meteoalarm en su API JSON
(`info`, `area`, `geocode` y `parameter` como listas), y `alert_from_cap` lo normaliza:
- elige el bloque `info` del idioma preferido (por defecto español y luego inglés);
- instantes a UTC con 'Z'; `severity` en minúsculas (unknown|minor|moderate|severe|extreme);
- `level` y `hazard` desde los parámetros `awareness_level` ("2; yellow; Moderate") y
  `awareness_type` ("10; Rain") de Meteoalarm/AEMET;
- polígonos CAP ("lat,lon lat,lon …") a GeoJSON MultiPolygon [lon, lat];
- `references` (avisos que este sustituye) en `properties["references"]`.
"""

import xml.etree.ElementTree as ET
from typing import Any

from .store.models import SEVERITIES, Alert
from .timeutil import norm_iso

NS = "{urn:oasis:names:tc:emergency:cap:1.2}"
_LISTS = {"info", "area", "geocode", "parameter", "polygon", "circle", "category", "responseType",
          "eventCode", "resource"}
_HAZARD_ALIASES = {"coastalevent": "coastal-event", "forestfire": "forest-fire", "rainflood": "rain-flood"}


def _element_to_dict(el: ET.Element) -> Any:
    children = list(el)
    if not children:
        return (el.text or "").strip()
    out: dict[str, Any] = {}
    for child in children:
        tag = child.tag.removeprefix(NS)
        value = _element_to_dict(child)
        if tag in _LISTS:
            out.setdefault(tag, []).append(value)
        else:
            out[tag] = value
    return out


def parse_cap_xml(text: str | bytes) -> dict:
    """XML CAP 1.2 → diccionario. ElementTree no resuelve entidades externas (sin XXE)."""
    root = ET.fromstring(text)
    if root.tag.removeprefix(NS) != "alert":
        raise ValueError(f"no es un aviso CAP: <{root.tag}>")
    return _element_to_dict(root)


def _params(info: dict) -> dict[str, str]:
    return {p.get("valueName"): p.get("value") for p in info.get("parameter") or [] if isinstance(p, dict)}


def _polygon(text: str) -> list[list[float]] | None:
    try:
        ring = [[float(lon), float(lat)] for lat, lon in (pair.split(",") for pair in text.split())]
    except ValueError:
        return None
    return ring if len(ring) >= 4 else None


def _pick_info(infos: list[dict], languages: tuple[str, ...]) -> dict:
    for lang in languages:
        for info in infos:
            if str(info.get("language", "")).lower().startswith(lang):
                return info
    return infos[0]


def alert_from_cap(cap: dict, source: str, languages: tuple[str, ...] = ("es", "en")) -> Alert:
    infos = [i for i in cap.get("info") or [] if isinstance(i, dict)]
    if not cap.get("identifier") or not infos:
        raise ValueError("aviso CAP sin identifier o sin info")
    info = _pick_info(infos, languages)
    params = _params(info)
    level = (params.get("awareness_level") or "").split(";")
    hazard = (params.get("awareness_type") or "").split(";")
    areas, polygons = [], []
    for area in info.get("area") or []:
        geocodes = {g.get("valueName"): g.get("value") for g in area.get("geocode") or [] if isinstance(g, dict)}
        areas.append({"name": area.get("areaDesc"), "geocodes": geocodes})
        polygons += [p for p in (_polygon(t) for t in area.get("polygon") or []) if p]
    msg_type = str(cap.get("msgType") or "Alert").lower()
    status = "cancelled" if msg_type == "cancel" else str(cap.get("status") or "Actual").lower()
    severity = str(info.get("severity") or "Unknown").lower()
    sent = norm_iso(cap["sent"]) if cap.get("sent") else norm_iso(info["effective"])
    references = [r.split(",")[1] for r in str(cap.get("references") or "").split() if r.count(",") >= 2]
    hazard_name = hazard[1].strip().lower().replace(" ", "-") if len(hazard) > 1 else None
    return Alert(
        source=source, external_id=str(cap["identifier"]), event=info.get("event") or "aviso",
        severity=severity if severity in SEVERITIES else "unknown", sent=sent,
        expires=norm_iso(info["expires"]), onset=norm_iso(info["onset"]) if info.get("onset") else None,
        status=status, msg_type=msg_type, certainty=(info.get("certainty") or "").lower() or None,
        urgency=(info.get("urgency") or "").lower() or None,
        level=level[1].strip().lower() if len(level) > 1 else None,
        hazard=_HAZARD_ALIASES.get(hazard_name, hazard_name) if hazard_name else None,
        headline=info.get("headline"), description=info.get("description"), instruction=info.get("instruction"),
        language=info.get("language"), sender=info.get("senderName") or cap.get("sender"), web=info.get("web"),
        areas=areas,
        geometry={"type": "MultiPolygon", "coordinates": [[ring] for ring in polygons]} if polygons else None,
        properties={k: v for k, v in {
            "references": references or None, "category": info.get("category"),
            "effective": norm_iso(info["effective"]) if info.get("effective") else None,
            "languages": sorted({i.get("language") for i in infos if i.get("language")}) or None,
        }.items() if v},
    )

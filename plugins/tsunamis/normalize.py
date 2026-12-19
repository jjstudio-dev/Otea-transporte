"""Tsunamis: normalización pura (sin E/S) de los feeds Atom de los centros de alerta de NOAA (tsunami.gov)."""

import re
import xml.etree.ElementTree as ET

from dash_core.sdk import Event, norm_iso

NS = {"a": "http://www.w3.org/2005/Atom", "geo": "http://www.w3.org/2003/01/geo/wgs84_pos#"}
# Categorías del boletín: solo «Information» es informativa; el resto son avisos de amenaza real
THREAT = {"warning": "aviso", "advisory": "advertencia", "watch": "vigilancia", "threat": "amenaza"}
MAGNITUDE = re.compile(r"Preliminary Magnitude:\s*([\d.]+)\s*\(?([A-Za-z]*)\)?")
CATEGORY = re.compile(r"Category:\s*([A-Za-z ]+?)\s*Bulletin")
NOTE = re.compile(r"Note:\s*(.*?)\s*Definition:", re.DOTALL)


def _num(text) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def parse_feed(xml_text: str, center: str) -> list[dict]:
    """Feed Atom → boletines con categoría, magnitud preliminar y epicentro. Un boletín sin hora se descarta."""
    root = ET.fromstring(xml_text)
    out = []
    for entry in root.findall("a:entry", NS):
        updated = entry.findtext("a:updated", namespaces=NS)
        uid = entry.findtext("a:id", namespaces=NS)
        if not updated or not uid:
            continue
        summary = entry.find("a:summary", NS)
        text = " ".join(" ".join(summary.itertext()).split()) if summary is not None else ""
        category = (m.group(1).strip() if (m := CATEGORY.search(text)) else None)
        mag = MAGNITUDE.search(text)
        note = NOTE.search(text)
        links = {link.get("title"): link.get("href") for link in entry.findall("a:link", NS)}
        out.append({"id": uid.removeprefix("urn:uuid:"), "center": center,
                    "region": (entry.findtext("a:title", namespaces=NS) or "").strip(),
                    "issued_at": norm_iso(updated), "lat": _num(entry.findtext("geo:lat", namespaces=NS)),
                    "lon": _num(entry.findtext("geo:long", namespaces=NS)), "category": category,
                    "magnitude": _num(mag.group(1)) if mag else None,
                    "magnitude_unit": (mag.group(2) or None) if mag else None,
                    "note": note.group(1).strip() if note else None, "bulletin_url": links.get("Bulletin"),
                    "cap_url": links.get("CapXML document")})
    return out


def is_threat(bulletin: dict) -> bool:
    return (bulletin.get("category") or "").strip().lower() in THREAT


def to_event(b: dict) -> Event | None:
    """Solo los boletines de amenaza real son evento; los informativos se quedan en el estado del centro."""
    if not is_threat(b):
        return None
    kind = THREAT[b["category"].strip().lower()]
    return Event("tsunamis", b["id"], "tsunami", b["issued_at"], lat=b["lat"], lon=b["lon"],
                 title=f"Tsunami: {kind} · {b['region']}", magnitude=b["magnitude"], magnitude_unit=b["magnitude_unit"],
                 updated_at=b["issued_at"], url=b["bulletin_url"],
                 properties={k: v for k, v in {"category": b["category"], "center": b["center"], "note": b["note"],
                                               "cap_url": b["cap_url"]}.items() if v})

"""Volcanes: normalización pura (sin E/S) del informe semanal de actividad volcánica de Smithsonian/USGS (GVP)."""

import html
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from dash_core.sdk import Event, iso

GEORSS = "{http://www.georss.org/georss}"
TITLE = re.compile(r"^(?P<name>.+?) \((?P<country>[^)]+)\) - Report for (?P<period>.+?) - (?P<activity>.+)$")
VN = re.compile(r"#vn_(\d+)")
ACTIVITY = {"new eruptive activity": "new", "continuing eruptive activity": "continuing",
            "new unrest": "unrest", "continuing unrest": "unrest"}


def _plain(text: str) -> str:
    """Descripción HTML escapada → texto plano de una línea."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(text or ""))).split())


def parse_report(xml_bytes: bytes) -> list[dict]:
    """RSS → una ficha por volcán del informe. Se descartan los ítems sin título válido, número GVP o posición."""
    root = ET.fromstring(xml_bytes)
    out = []
    for item in root.iter("item"):
        m = TITLE.match((item.findtext("title") or "").strip())
        vn = VN.search(item.findtext("guid") or "")
        point = (item.findtext(f"{GEORSS}point") or "").split()
        if not m or not vn or len(point) != 2:
            continue
        try:
            lat, lon = float(point[0]), float(point[1])
            published = iso(parsedate_to_datetime(item.findtext("pubDate")))
        except (TypeError, ValueError):
            continue
        out.append({"vn": vn.group(1), "name": m["name"].strip(), "country": m["country"].strip(),
                    "lat": lat, "lon": lon,
                    "period": m["period"].strip(), "activity": ACTIVITY.get(m["activity"].strip().lower(), "other"),
                    "activity_label": m["activity"].strip(), "published_at": published,
                    "summary": _plain(item.findtext("description"))[:1200], "url": item.findtext("link")})
    return out


def to_event(v: dict) -> Event:
    """Un volcán del informe semanal = un evento por volcán y semana (el informe cambia cada jueves)."""
    return Event("volcanes", f"{v['vn']}-{v['published_at'][:10]}", "volcano", v["published_at"], lat=v["lat"],
                 lon=v["lon"], title=f"{v['name']} ({v['country']}) · {v['activity_label']}",
                 updated_at=v["published_at"], url=v["url"], origin="official",
                 properties={"volcano": v["name"], "country": v["country"], "period": v["period"],
                             "activity": v["activity"], "summary": v["summary"], "gvp_number": v["vn"]})

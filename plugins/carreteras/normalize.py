"""Normalización pura del addon carreteras: incidencias de la DGT en DATEX II v3 (sin E/S).

Publicación `SituationPublication` del Punto de Acceso Nacional de la DGT (nap.dgt.es, verificada el 21-10-2026):
~500 situaciones con sus registros (`situationRecord`), cada uno con causa, gestión de la vía, carretera, punto
kilométrico, municipio y coordenadas. Las obras que solo cierran carriles se descartan: no interesan para avisar.
"""

import io
import xml.etree.ElementTree as ET
from typing import Any

from dash_core.sdk import Event, norm_iso

NS = {"sit": "http://levelC/schema/3/situation", "loc": "http://levelC/schema/3/locationReferencing",
      "com": "http://levelC/schema/3/common", "lse": "http://levelC/schema/3/locationReferencingSpanishExtension",
      "xsi": "http://www.w3.org/2001/XMLSchema-instance"}
XSI_TYPE = f"{{{NS['xsi']}}}type"
LABEL = {"flooding": "Inundación", "rockfalls": "Desprendimiento", "accident": "Accidente",
         "roadClosed": "Carretera cortada", "vehicleStuck": "Vehículo detenido", "damagedRoadSurface": "Firme dañado",
         "objectOnTheRoad": "Objeto en la calzada",
         "obstructionOnTheRoad": "Obstáculo en la calzada", "snowfall": "Nieve", "fog": "Niebla", "fire": "Incendio",
         "carriagewayClosures": "Calzada cortada", "slowTraffic": "Tráfico lento", "landslips": "Corrimiento de tierra",
         "roadSurfaceInPoorCondition": "Firme en mal estado"}
NATURAL = {"flooding", "rockfalls", "landslips", "snowfall", "fire", "fog", "avalanches", "mudslide"}


def _txt(el: ET.Element, path: str) -> str | None:
    found = el.find(path, NS)
    return found.text.strip() if found is not None and found.text else None


def _detail(rec: ET.Element) -> str | None:
    """El tipo detallado de la causa (flooding, accident…), sea cual sea su etiqueta."""
    detailed = rec.find("sit:cause/sit:detailedCauseType", NS)
    if detailed is not None and len(detailed):
        return (detailed[0].text or "").strip() or None
    return None


def parse(xml: bytes) -> list[dict[str, Any]]:
    out = []
    for _, sit in ET.iterparse(io.BytesIO(xml), events=("end",)):
        if sit.tag != f"{{{NS['sit']}}}situation":
            continue
        for rec in sit.findall("sit:situationRecord", NS):
            cause = _txt(rec, "sit:cause/sit:causeType")
            detail = _detail(rec)
            mgmt = _txt(rec, "sit:roadOrCarriagewayOrLaneManagementType")
            if cause == "roadMaintenance" and mgmt != "roadClosed":
                continue                                            # obras sin corte total: ruido
            if _txt(rec, "sit:validity/com:validityStatus") not in (None, "active"):
                continue
            lat = _txt(rec, ".//loc:pointCoordinates/loc:latitude")
            lon = _txt(rec, ".//loc:pointCoordinates/loc:longitude")
            if lat is None or lon is None:
                continue
            kind = "roadClosed" if mgmt == "roadClosed" else detail or cause
            out.append({"id": rec.get("id"), "kind": kind, "cause": cause, "detail": detail, "management": mgmt,
                        "record_type": (rec.get(XSI_TYPE) or "").split(":")[-1],
                        "road": _txt(rec, ".//loc:roadInformation/loc:roadName"),
                        "km": _txt(rec, ".//lse:kilometerPoint"), "municipality": _txt(rec, ".//lse:municipality"),
                        "province": _txt(rec, ".//lse:province"), "lat": float(lat), "lon": float(lon),
                        "start": norm_iso(_txt(rec, "sit:validity/com:validityTimeSpecification/com:overallStartTime")
                                          or _txt(rec, "sit:situationRecordCreationTime")),
                        "natural": detail in NATURAL})
        sit.clear()
    return out


def title(inc: dict[str, Any]) -> str:
    what = LABEL.get(inc["kind"], LABEL.get(inc.get("detail") or "", "Incidencia"))
    if inc["kind"] == "roadClosed" and inc.get("detail") in LABEL and inc["detail"] != "roadworks":
        what = f"Carretera cortada ({LABEL[inc['detail']].lower()})"
    where = " ".join(x for x in (inc.get("road"), f"km {inc['km']}" if inc.get("km") else None) if x)
    return f"{what} · {where}" if where else what


def level(inc: dict[str, Any]) -> str | None:
    if inc["natural"] and (inc["kind"] == "roadClosed" or inc.get("detail") == "flooding"):
        return "orange"
    if inc["kind"] in ("roadClosed", "accident", "rockfalls", "flooding", "landslips"):
        return "yellow"
    return None


def events(incidents: list[dict[str, Any]], source: str = "carreteras") -> list[Event]:
    return [Event(source, i["id"], "road_incident", i["start"], lat=i["lat"], lon=i["lon"], title=title(i),
                  url="https://infocar.dgt.es/etraffic/", origin="official",
                  properties={k: i[k] for k in ("kind", "cause", "detail", "management", "road", "km", "municipality",
                                                  "province", "natural")}) for i in incidents]

"""Avisos oficiales de Renfe (alerts.json) e incidencias derivadas de retrasos. Puro, sin E/S.

Los textos de Renfe llegan con U+FFFD en lugar de las vocales acentuadas («aver�a»), a veces en euskera y castellano
separados por « // ». Por eso la clasificación busca raíces sin acentos y descarta U+FFFD.
"""

import math
import unicodedata
from typing import Any

from dash_core.sdk import from_epoch

from .normalize import percentile

# Prefijo de 2 cifras del route_id de Cercanías → (núcleo, lat, lon, radio km). Se comprobó con routes.txt
NUCLEOS = {
    "10": ("Madrid", 40.42, -3.70, 60), "20": ("Asturias", 43.45, -5.80, 60), "30": ("Sevilla", 37.40, -5.98, 50),
    "31": ("Cádiz", 36.55, -6.15, 45), "32": ("Málaga", 36.70, -4.50, 40), "40": ("Valencia", 39.47, -0.38, 70),
    "41": ("Murcia y Alicante", 38.10, -1.00, 80), "45": ("Cartagena", 37.60, -0.98, 25),
    "46": ("Ferrol", 43.48, -8.23, 25), "51": ("Rodalies de Catalunya", 41.60, 2.00, 90),
    "60": ("Bilbao", 43.26, -2.93, 40), "61": ("San Sebastián", 43.30, -1.98, 40),
    "62": ("Santander", 43.46, -3.80, 40), "70": ("Zaragoza", 41.65, -0.88, 40),
}
LEVEL_RANK = {"green": 0, "yellow": 1, "orange": 2, "red": 3}
SEVERITY = {"green": "minor", "yellow": "minor", "orange": "moderate", "red": "severe"}
# Raíces (sin acentos, en minúsculas) por nivel. El primer nivel que coincide, de mayor a menor, gana
STEMS = {
    "red": ("descarril", "arrollamiento", "accidente", "colisi", "incendio", "evacua"),
    "orange": ("interrump", "suspend", "sin servicio", "no se puede garantizar", "alternativo por carretera",
               "no presta", "no prestan", "corte", "cancel"),
    "yellow": ("retras", "aver", "incidencia", "catenar", "reajuste", "limitaci", "frecuencia"),
}
NOISE = ("pruebas, disculpen",)
KM_PER_DEG = 111.195


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def fold(text: str) -> str:
    """Minúsculas, sin acentos y sin el carácter de sustitución de Renfe."""
    plain = unicodedata.normalize("NFD", text.replace("�", "")).lower()
    return "".join(c for c in plain if unicodedata.category(c) != "Mn")


def spanish_part(text: str) -> str:
    """Los avisos del País Vasco vienen «euskera // castellano»: se queda con el castellano."""
    parts = [p.strip() for p in text.split(" // ") if p.strip()]
    return parts[-1] if parts else text.strip()


def classify(text: str, entity_id: str = "") -> dict[str, Any] | None:
    """Nivel, fenómeno y gravedad de un aviso por palabras clave; None si es ruido (p. ej. un aviso de pruebas)."""
    plain = fold(text)
    if not plain or any(plain.startswith(n) for n in NOISE):
        return None
    level = next((lv for lv in ("red", "orange", "yellow") if any(s in plain for s in STEMS[lv])), "green")
    hazard = "rail-disruption"
    if "obras" in plain:                       # obras programadas: aviso informativo, no incidencia
        level, hazard = min(level, "yellow", key=LEVEL_RANK.get), "rail-works"
    elif entity_id.startswith("INFO_") or "ascensor" in plain or "escalera" in plain:
        level, hazard = "green", "rail-station"
    return {"level": level, "severity": SEVERITY[level], "hazard": hazard, "grave": level == "red"}


def nucleo_of_route(route_id: str | None) -> str | None:
    prefix = (route_id or "")[:2]
    return prefix if prefix in NUCLEOS else None


def parse_alerts(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Avisos del feed. Sin fecha de fin: un aviso vive mientras siga en el feed."""
    out = []
    for ent in doc.get("entity") or []:
        al = ent.get("alert") or {}
        translations = (al.get("descriptionText") or {}).get("translation") or []
        text = next((t.get("text") for t in translations if t.get("language") == "es"), None) \
            or (translations[0].get("text") if translations else None)
        if not ent.get("id") or not text:
            continue
        informed = al.get("informedEntity") or []
        start = ((al.get("activePeriod") or [{}])[0]).get("start")
        routes = sorted({i["routeId"] for i in informed if i.get("routeId")})
        out.append({
            "id": ent["id"],
            "kind": "info" if ent["id"].startswith("INFO_") else "aviso",
            "text": spanish_part(text),
            "start": from_epoch(int(start)) if start else None,
            "routes": routes,
            "stops": sorted({i["stopId"] for i in informed if i.get("stopId")}),
            "nucleos": sorted({n for n in (nucleo_of_route(r) for r in routes) if n}),
        })
    return out


def feed_age_h(doc: dict[str, Any], now_ts: float) -> float | None:
    ts = (doc.get("header") or {}).get("timestamp")
    try:
        return round((now_ts - int(ts)) / 3600, 1)
    except (TypeError, ValueError):
        return None


def nucleo_of_point(lat: float, lon: float) -> str | None:
    """Núcleo de Cercanías cuyo círculo contiene el punto (el más cercano si hay solape)."""
    found = [(km(lat, lon, c_lat, c_lon), key) for key, (_, c_lat, c_lon, radius) in NUCLEOS.items()
             if km(lat, lon, c_lat, c_lon) <= radius]
    return min(found)[1] if found else None


def delay_anomalies(trains: list[dict], *, min_trains: int, delay_min: float) -> list[dict[str, Any]]:
    """Núcleos de Cercanías con un retraso generalizado: p90 del retraso ≥ umbral con suficientes trenes medidos."""
    groups: dict[str, list[float]] = {}
    for t in trains:
        if t["product"] != "cercanias" or t["delay_s"] is None or t["cancelled"]:
            continue
        key = nucleo_of_point(t["lat"], t["lon"])
        if key:
            groups.setdefault(key, []).append(max(0, t["delay_s"]))
    found = []
    for key, delays in groups.items():
        p90 = percentile(delays, 0.9)
        if len(delays) >= min_trains and p90 is not None and p90 >= delay_min * 60:
            name, lat, lon, _ = NUCLEOS[key]
            found.append({"nucleo": key, "name": name, "lat": lat, "lon": lon, "trains": len(delays),
                          "p90_min": round(p90 / 60, 1), "late": sum(1 for d in delays if d >= delay_min * 60)})
    return found

"""Proximidad unificada: «lo importante cerca» de las ubicaciones vigiladas.

Un plugin aporta elementos con `ctx.provide("nearby", fn)`, donde `async fn(locations, radius_km)` devuelve una
lista de `NearbyItem`. El core los junta con los avisos (con geometría o con `location_id` en sus áreas) y con los
eventos cercanos, calcula distancia y ubicación más cercana y ordena: gravedad, después cercanía y actualidad.
Todo lo de aquí es puro (sin E/S): la ruta `/v1/nearby` hace la E/S.
"""

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .timeutil import parse_iso

LEVELS = ("green", "yellow", "orange", "red")
RANK = {lv: i for i, lv in enumerate(LEVELS)}
# Familias (los temas de la web): dan el icono y el color de la tarjeta
FAMILIES = ("tiempo", "agua", "mar", "montana", "cielo", "aire", "riesgos", "trafico", "ciudad", "energia", "camaras")


@dataclass
class NearbyItem:
    """Algo que conviene ver arriba del Panel. `lat`/`lon` o `location_id` (p. ej. un aviso por zona)."""

    kind: str                     # alert | gauge | rain | reservoir | sea | snow | earthquake | fire | cyclone | …
    title: str
    level: str                    # green | yellow | orange | red
    family: str = "riesgos"
    detail: str | None = None
    lat: float | None = None
    lon: float | None = None
    location_id: str | None = None
    observed_at: str | None = None
    expires: str | None = None
    url: str | None = None
    trend: str | None = None      # up | down | None
    id: str | None = None         # estable, para no repetir el mismo elemento
    source: str | None = None     # lo rellena el core con el id del plugin si falta
    distance_km: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def place(item: NearbyItem, locations: list[dict], radius_for) -> NearbyItem | None:
    """Asigna la ubicación más cercana y la distancia. None si queda fuera del radio de vigilancia de todas.

    `radius_for(loc)` da el radio de cada ubicación. Un elemento con `location_id` y sin coordenadas (un aviso de
    zona) se queda tal cual si esa ubicación existe.
    """
    by_id = {loc["id"]: loc for loc in locations}
    if item.lat is None or item.lon is None:
        return item if item.location_id in by_id else None
    if item.location_id in by_id:
        loc = by_id[item.location_id]
        item.distance_km = round(distance_km(item.lat, item.lon, loc["lat"], loc["lon"]), 1)
        return item if item.distance_km <= radius_for(loc) else None
    best = None
    for loc in locations:
        d = distance_km(item.lat, item.lon, loc["lat"], loc["lon"])
        if d <= radius_for(loc) and (best is None or d < best[0]):
            best = (d, loc)
    if best is None:
        return None
    item.distance_km, item.location_id = round(best[0], 1), best[1]["id"]
    return item


def sort_key(item: NearbyItem, now: datetime) -> tuple:
    """Gravedad primero; a igual gravedad, lo más cercano y después lo más reciente."""
    age_h = (now - parse_iso(item.observed_at)).total_seconds() / 3600 if item.observed_at else 24.0
    return (-RANK.get(item.level, 0), item.distance_km if item.distance_km is not None else 0.0, age_h)


def rank(items: list[NearbyItem], now: datetime, min_level: str = "yellow", limit: int = 50) -> list[NearbyItem]:
    """Filtra por nivel mínimo, quita repetidos (mismo `id`, se queda el más grave) y ordena."""
    floor = RANK.get(min_level, 1)
    best: dict[str, NearbyItem] = {}
    for it in items:
        if RANK.get(it.level, 0) < floor:
            continue
        key = it.id or f"{it.source}:{it.kind}:{it.title}:{it.location_id}"
        if key not in best or RANK[it.level] > RANK[best[key].level]:
            best[key] = it
    return sorted(best.values(), key=lambda it: sort_key(it, now))[:limit]


# ---------------------------------------------------------------- eventos y avisos del core
_ALERT_LEVEL = {"yellow": "yellow", "orange": "orange", "red": "red", "green": "green"}
_SEVERITY_LEVEL = {"minor": "yellow", "moderate": "yellow", "severe": "orange", "extreme": "red"}
_EVENT_FAMILY = {"earthquake": "riesgos", "fire": "riesgos", "flood": "agua", "volcano": "riesgos",
                 "aircraft_emergency": "trafico", "gnss_interference": "trafico", "aircraft_loitering": "trafico"}


# Intensidad macrosísmica (Mercalli) estimada: ecuación global de Allen, Wald y Worden (2012) con distancia
# hipocentral. Es una estimación: la sentida de verdad depende del suelo y del edificio.
IPE = (2.085, 1.428, -1.402, 0.078, -0.209)
MMI_LABEL = {1: "I (no sentido)", 2: "II (muy débil)", 3: "III (débil)", 4: "IV (ligera)", 5: "V (moderada)",
             6: "VI (fuerte)", 7: "VII (muy fuerte)", 8: "VIII (severa)", 9: "IX (violenta)", 10: "X (extrema)"}


def mmi_at(magnitude: float, distance_km: float, depth_km: float | None = None) -> float:
    c0, c1, c2, c3, c4 = IPE
    r = math.hypot(distance_km, depth_km if depth_km is not None else 10.0)
    mmi = c0 + c1 * magnitude + c2 * math.log(math.sqrt(r ** 2 + (1 + c3 * math.exp(magnitude - 5)) ** 2))
    if r > 50:
        mmi += c4 * math.log(r / 50)
    return round(max(1.0, min(10.0, mmi)), 1)


def _max_level(*levels: str | None) -> str | None:
    found = [lv for lv in levels if lv in RANK]
    return max(found, key=RANK.get) if found else None


def event_level(ev: dict) -> str | None:
    """Nivel de un evento cercano (ya filtrado por radio). None si no merece salir arriba."""
    t, mag, dist = ev.get("type"), ev.get("magnitude"), ev.get("distance_km") or 0
    props = ev.get("properties") or {}
    alert = props.get("alert")                           # GDACS y PAGER de USGS traen su propio nivel
    if t == "earthquake":
        by_mmi = None
        if mag is not None:
            mmi = mmi_at(mag, dist, ev.get("depth_km"))
            by_mmi = "red" if mmi >= 6 else "orange" if mmi >= 4.5 else "yellow" if mmi >= 3 else None
        tsunami = "orange" if props.get("tsunami") in (1, "1", True) else None
        return _max_level(by_mmi, tsunami, alert if alert in ("yellow", "orange", "red") else None)
    if alert in ("orange", "red"):
        return alert
    if t == "fire":
        return "orange" if dist <= 10 else "yellow" if dist <= 50 else None
    if t == "aircraft_emergency":
        return "orange"
    if t in ("volcano", "flood"):
        return "orange" if dist <= 100 else "yellow"
    if t in ("gnss_interference", "aircraft_loitering"):
        return "yellow"
    return None


def from_event(ev: dict) -> NearbyItem | None:
    level = event_level(ev)
    if level is None or ev.get("lat") is None:
        return None
    detail = None
    if ev.get("type") == "earthquake" and ev.get("magnitude") is not None:
        mmi = mmi_at(ev["magnitude"], ev.get("distance_km") or 0, ev.get("depth_km"))
        detail = f"Intensidad estimada aquí: {MMI_LABEL[int(round(mmi))]}"
        if (ev.get("properties") or {}).get("tsunami") in (1, "1", True):
            detail += " · USGS indica posible tsunami: sigue los avisos oficiales"
    return NearbyItem(kind=ev["type"], title=ev.get("title") or ev["type"], level=level, detail=detail,
                      family=_EVENT_FAMILY.get(ev["type"], "riesgos"), lat=ev["lat"], lon=ev["lon"],
                      observed_at=ev.get("started_at"), url=ev.get("url"), source=ev.get("source"),
                      id=f"event:{ev.get('source')}:{ev.get('external_id')}")


def from_alert(alert: dict) -> list[NearbyItem]:
    """Elementos de un aviso: uno por ubicación de sus áreas (`geocodes.location_id`) o uno con su punto."""
    level = _ALERT_LEVEL.get(alert.get("level") or "") or _SEVERITY_LEVEL.get(alert.get("severity") or "")
    if not level:
        return []
    common = dict(kind="alert", title=alert.get("headline") or alert.get("event") or "Aviso", level=level,
                  family="agua" if alert.get("hazard") == "flood" else "riesgos", detail=alert.get("event"),
                  observed_at=alert.get("onset") or alert.get("sent"), expires=alert.get("expires"),
                  url=alert.get("web"), source=alert.get("source"))
    geom = alert.get("geometry") or {}
    lat = lon = None
    if geom.get("type") == "Point":
        lon, lat = geom["coordinates"][:2]
    locs = [a.get("geocodes", {}).get("location_id") for a in alert.get("areas") or []]
    locs = [x for x in locs if x]
    if locs:
        return [NearbyItem(**common, lat=lat, lon=lon, location_id=loc_id, id=f"alert:{alert['source']}:"
                           f"{alert['external_id']}:{loc_id}") for loc_id in locs]
    if lat is not None:
        return [NearbyItem(**common, lat=lat, lon=lon, id=f"alert:{alert['source']}:{alert['external_id']}")]
    return []

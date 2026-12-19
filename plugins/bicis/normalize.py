"""Bicis compartidas: normalización pura (sin E/S) de las redes de CityBikes."""

from dash_core.sdk import norm_iso

# Redes de las grandes ciudades españolas (id de CityBikes → ciudad). Las 77 que hay serían ~70 peticiones por pasada.
NETWORKS = {
    "bicimad": "Madrid", "bicing": "Barcelona", "valenbisi": "Valencia", "sevici": "Sevilla", "bizi": "Zaragoza",
    "bilbon-bizi": "Bilbao", "dbizi": "San Sebastián", "nbici": "Pamplona", "bicipalma": "Palma", "biki": "Valladolid",
    "mugibike": "Vitoria-Gasteiz", "gijon": "Gijón", "bicicorunha": "A Coruña", "tuebici": "Santander",
    "bicilog": "Logroño", "sitycleta-las-palmas-las-palmas-de-gran-canaria": "Las Palmas de Gran Canaria",
}


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def parse_network(payload: dict, network_id: str, city: str) -> list[dict]:
    """Respuesta de `/v2/networks/<id>` → estaciones con bicis libres y huecos libres (null si la red no lo da)."""
    out = []
    for s in (payload.get("network") or {}).get("stations") or []:
        lat, lon = s.get("latitude"), s.get("longitude")
        if not isinstance(lat, int | float) or not isinstance(lon, int | float):
            continue
        extra = s.get("extra") or {}
        bikes, free = _count(s.get("free_bikes")), _count(s.get("empty_slots"))
        out.append({"id": f"{network_id}:{s['id']}", "network": network_id, "city": city,
                    "name": (s.get("name") or "").strip().lstrip("_").replace("_", " "), "lat": lat, "lon": lon,
                    "bikes": bikes, "free_slots": free,
                    "slots": _count(extra.get("slots")) or (bikes + free if None not in (bikes, free) else None),
                    "online": False if extra.get("online") is False or extra.get("renting") is False else True,
                    "updated_at": _stamp(s.get("timestamp"))})
    return out


def _stamp(value) -> str | None:
    """CityBikes escribe «…+00:00Z» (offset y Z a la vez): se quita la Z sobrante y se normaliza."""
    if not isinstance(value, str):
        return None
    try:
        return norm_iso(value[:-1] if value.endswith("+00:00Z") else value)
    except ValueError:
        return None


def summarize(stations: list[dict]) -> list[dict]:
    """Totales por red para la vista resumen y la exportación estática."""
    nets: dict[str, dict] = {}
    for s in stations:
        n = nets.setdefault(s["network"], {"network": s["network"], "city": s["city"], "stations": 0, "bikes": 0,
                                            "free_slots": 0, "empty_stations": 0, "full_stations": 0})
        n["stations"] += 1
        n["bikes"] += s["bikes"] or 0
        n["free_slots"] += s["free_slots"] or 0
        n["empty_stations"] += 1 if s["bikes"] == 0 else 0
        n["full_stations"] += 1 if s["free_slots"] == 0 else 0
    return sorted(nets.values(), key=lambda n: -n["stations"])

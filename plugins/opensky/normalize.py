"""OpenSky: normalización pura (sin E/S) de los vectores de estado de `/api/states/all`."""

from dash_core.sdk import from_epoch

CATEGORIES = {2: "ligero", 3: "pequeño", 4: "grande", 5: "gran carga", 6: "pesado", 7: "alto rendimiento",
              8: "helicóptero", 9: "planeador", 10: "globo", 11: "paracaidista", 14: "dron"}


def _at(values: list, i: int):
    return values[i] if len(values) > i else None


def normalize_states(payload: dict) -> list[dict]:
    """Vectores de estado → aviones con unidades SI. Sin posición no hay avión; null si el dato no viene."""
    out = []
    for s in (payload or {}).get("states") or []:
        if not isinstance(s, list) or not s or not isinstance(s[0], str):
            continue
        lon, lat = _at(s, 5), _at(s, 6)
        if not isinstance(lon, int | float) or not isinstance(lat, int | float):
            continue
        seen = _at(s, 3) or _at(s, 4)
        alt = _at(s, 13) if _at(s, 13) is not None else _at(s, 7)
        callsign = (_at(s, 1) or "").strip()
        out.append({"id": s[0], "label": callsign or s[0].upper(), "callsign": callsign or None,
                    "country": _at(s, 2), "lat": lat, "lon": lon, "alt_m": alt, "on_ground": bool(_at(s, 8)),
                    "speed_ms": _at(s, 9), "heading_deg": _at(s, 10), "vertical_rate_ms": _at(s, 11),
                    "squawk": _at(s, 14), "category": CATEGORIES.get(_at(s, 17)),
                    "updated_at": from_epoch(seen) if isinstance(seen, int | float) else None})
    return out


def merge_boxes(batches: list[list[dict]]) -> list[dict]:
    """Une las respuestas de varias zonas sin duplicar aviones (gana la posición más reciente)."""
    best: dict[str, dict] = {}
    for item in (i for batch in batches for i in batch):
        if item["id"] not in best or (item["updated_at"] or "") > (best[item["id"]]["updated_at"] or ""):
            best[item["id"]] = item
    return list(best.values())

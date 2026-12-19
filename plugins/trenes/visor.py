"""Visores de tiempo real de Renfe (flota.json de Cercanías y flotaLD.json de Alta Velocidad/Larga/Media distancia).

Traen lo que el GTFS-RT no da: origen y destino, vía, matrícula del material y el código de producto. Puro, sin E/S.
Los retrasos llegan como texto en minutos y las horas, en hora local de Madrid sin zona.
"""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")


def local_to_iso(value: Any) -> str | None:
    """«2026-10-30T22:09:00» (hora de Madrid) → «2026-10-30T21:09:00Z»; None si no se entiende."""
    try:
        naive = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return naive.replace(tzinfo=MADRID).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _minutes_to_s(value: Any) -> int | None:
    try:
        return int(float(value)) * 60
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def parse_flota_ld(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Trenes de AV/LD/MD por número comercial."""
    out = {}
    for t in doc.get("trenes") or []:
        number = _text(t.get("codComercial"))
        if not number:
            continue
        out[number] = {
            "origin_id": _text(t.get("codOrigen")), "destination_id": _text(t.get("codDestino")),
            "prev_stop_id": _text(t.get("codEstAnt")), "next_stop_id": _text(t.get("codEstSig")),
            "next_stop_at": local_to_iso(t.get("horaLlegadaSigEst")),
            "product_code": t.get("codProduct"), "unit": _text(t.get("mat")),
            "delay_s": _minutes_to_s(t.get("ultRetraso")), "accessible": t.get("accesible"),
            "track": None, "next_track": None, "progress": None,
        }
    return out


def parse_flota_cercanias(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Trenes de Cercanías por id de viaje (el mismo que usa el GTFS-RT)."""
    out = {}
    for t in doc.get("trenes") or []:
        trip_id = _text(t.get("tripId"))
        if not trip_id:
            continue
        out[trip_id] = {
            "origin_id": _text(t.get("codEstOrig")), "destination_id": _text(t.get("codEstDest")),
            "prev_stop_id": _text(t.get("codEstAct")), "next_stop_id": _text(t.get("codEstSig")),
            "next_stop_at": local_to_iso(t.get("horaLlegadaSigEst")),
            "product_code": None, "unit": None, "nucleo": _text(t.get("nucleo")),
            "delay_s": _minutes_to_s(t.get("retrasoMin")), "accessible": t.get("accesible"),
            "track": _text(t.get("via")), "next_track": _text(t.get("nextVia")), "progress": _text(t.get("porAvanc")),
        }
    return out


def enrich(trains: list[dict], cercanias: dict[str, dict], larga: dict[str, dict], stops: dict) -> None:
    """Añade a cada tren los campos del visor (sin pisar lo que ya trae el GTFS-RT). Modifica `trains`."""
    def name(stop_id: str | None) -> str | None:
        found = stops.get(stop_id) if stop_id else None
        return found[0] if found else None

    for t in trains:
        if t["product"] == "cercanias":
            v = cercanias.get(t.get("trip_id") or "")
        elif t["product"] == "larga_distancia":
            v = larga.get(t.get("commercial_number") or "")
        else:
            v = None
        if v is None:
            continue
        for key in ("track", "next_track", "progress", "unit", "product_code", "accessible"):
            t[key] = v.get(key)
        t["origin_id"], t["origin_name"] = v["origin_id"], name(v["origin_id"])
        t["destination_id"], t["destination_name"] = v["destination_id"], name(v["destination_id"])
        t["prev_stop_id"], t["prev_stop_name"] = v["prev_stop_id"], name(v["prev_stop_id"])
        if t.get("delay_s") is None:
            t["delay_s"] = v["delay_s"]
        if not t.get("next_stop_id"):
            t["next_stop_id"], t["next_stop_name"] = v["next_stop_id"], name(v["next_stop_id"])
            t["next_stop_at"] = v["next_stop_at"]
        t["visor"] = True


def add_route_hints(trains: list[dict], stops: dict) -> None:
    """Puntos del trayecto conocidos de cada tren, para dibujarlo donde no hay trazado (larga distancia, FGC).

    `route_before` (origen y parada anterior) y `route_after` (siguiente parada y destino) son listas [lat, lon] en el
    orden del recorrido; la posición del tren va en medio. Sin datos conocidos quedan vacías.
    """
    def point(stop_id: str | None) -> list[float] | None:
        found = stops.get(stop_id) if stop_id else None
        return [found[1], found[2]] if found else None

    def chain(*ids: str | None) -> list[list[float]]:
        out: list[list[float]] = []
        for i in ids:
            p = point(i)
            if p and (not out or out[-1] != p):
                out.append(p)
        return out

    for t in trains:
        t["route_before"] = chain(t.get("origin_id"), t.get("prev_stop_id"))
        t["route_after"] = chain(t.get("next_stop_id"), t.get("destination_id"))

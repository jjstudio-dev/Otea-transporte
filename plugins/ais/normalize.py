"""Barcos (AIS): normalización pura (sin E/S) de los mensajes de AISStream.

Formato documentado por AISStream (sin verificar en vivo: pide clave): cada mensaje trae `MessageType`, `MetaData`
(MMSI, nombre, posición, `time_utc`) y `Message.<MessageType>` con el contenido. Se usan los de posición de clase A
y B (`PositionReport`, `StandardClassBPositionReport`) y los datos estáticos (`ShipStaticData`: tipo y destino).
"""

from dash_core.sdk import iso, parse_iso

KN_MS = 0.514444           # nudo → m/s
POSITION_TYPES = ("PositionReport", "StandardClassBPositionReport")


def ship_kind(code) -> str | None:
    """Código de tipo de buque AIS → categoría en español (None si no se conoce)."""
    if not isinstance(code, int) or code <= 0:
        return None
    if code == 30:
        return "pesquero"
    if code in (31, 32, 52):
        return "remolcador"
    if code == 35:
        return "militar"
    if code in (36, 37):
        return "recreo"
    if code in (50, 51, 53, 55, 58):
        return "servicio"
    if 40 <= code < 50:
        return "alta velocidad"
    if 60 <= code < 70:
        return "pasaje"
    if 70 <= code < 80:
        return "carga"
    if 80 <= code < 90:
        return "petrolero"
    return "otro"


def _clean(text) -> str | None:
    text = (text or "").replace("@", " ").strip() if isinstance(text, str) else ""
    return text or None


def _time(meta: dict) -> str | None:
    """«2026-11-01 17:50:12.318353 +0000 UTC» → ISO UTC con Z."""
    raw = meta.get("time_utc")
    if not isinstance(raw, str):
        return None
    try:
        return iso(parse_iso(raw.replace(" +0000 UTC", "").replace(" ", "T", 1)))
    except ValueError:
        return None


def parse_message(msg: dict) -> dict | None:
    """Un mensaje de AISStream → {kind: "position"|"static", mmsi, …} o None si no sirve."""
    if not isinstance(msg, dict):
        return None
    kind, meta = msg.get("MessageType"), msg.get("MetaData") or {}
    body = (msg.get("Message") or {}).get(kind) or {}
    mmsi = meta.get("MMSI") or body.get("UserID")
    if not isinstance(mmsi, int) or isinstance(mmsi, bool):
        return None
    if kind == "ShipStaticData":
        return {"kind": "static", "mmsi": mmsi, "name": _clean(body.get("Name") or meta.get("ShipName")),
                "destination": _clean(body.get("Destination")), "ship_type": ship_kind(body.get("Type"))}
    if kind not in POSITION_TYPES:
        return None
    lat, lon = body.get("Latitude"), body.get("Longitude")
    numeric = isinstance(lat, int | float) and isinstance(lon, int | float)
    if not numeric or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None                                           # 91/181 es «posición no disponible» en AIS
    sog, cog, heading = body.get("Sog"), body.get("Cog"), body.get("TrueHeading")
    course = heading if isinstance(heading, int | float) and heading < 360 else (
        cog if isinstance(cog, int | float) and cog < 360 else None)
    return {"kind": "position", "mmsi": mmsi, "name": _clean(meta.get("ShipName")), "lat": lat, "lon": lon,
            "speed_ms": round(sog * KN_MS, 2) if isinstance(sog, int | float) and sog < 102.3 else None,
            "heading_deg": course, "at": _time(meta)}


def merge(vessels: dict[int, dict], parsed: dict) -> None:
    """Aplica un mensaje ya interpretado al estado de barcos (mmsi → ficha) conservando nombre, tipo y destino."""
    v = vessels.setdefault(parsed["mmsi"], {"mmsi": parsed["mmsi"]})
    for key, value in parsed.items():
        if key != "kind" and value is not None:
            v[key] = value


def to_item(v: dict) -> dict | None:
    """Ficha del estado → elemento de `/v1/tracks?type=vessel` (None si aún no tiene posición)."""
    if "lat" not in v:
        return None
    return {"id": str(v["mmsi"]), "label": v.get("name") or f"MMSI {v['mmsi']}", "lat": v["lat"], "lon": v["lon"],
            "alt_m": None, "heading_deg": v.get("heading_deg"), "speed_ms": v.get("speed_ms"),
            "ship_type": v.get("ship_type"), "destination": v.get("destination"),
            "military": v.get("ship_type") == "militar", "updated_at": v.get("at")}

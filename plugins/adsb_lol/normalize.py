"""Normalización de adsb.lol v2 (esquema compatible ADSBExchange v2). Puro, sin E/S."""

from typing import Any

from dash_core.sdk import TrackPoint

FT_TO_M = 0.3048
KT_TO_MS = 0.514444


def _alt_m(ac: dict) -> float | None:
    alt = ac.get("alt_baro", ac.get("alt_geom"))
    if alt == "ground":
        return 0.0
    return round(alt * FT_TO_M, 1) if isinstance(alt, (int, float)) else None


def normalize_aircraft(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Aviones con posición. military = bit 0 de dbFlags; gnss_degraded = NACp < 8 (aprox. método GPSJam)."""
    out = []
    for ac in payload.get("ac") or []:
        lat, lon, hexid = ac.get("lat"), ac.get("lon"), ac.get("hex")
        if lat is None or lon is None or not hexid:
            continue
        nac_p = ac.get("nac_p")
        out.append({
            "id": hexid.lower(),
            "label": (ac.get("flight") or "").strip() or ac.get("r") or hexid.upper(),
            "callsign": (ac.get("flight") or "").strip() or None,
            "lat": lat, "lon": lon,
            "alt_m": _alt_m(ac),
            "on_ground": ac.get("alt_baro") == "ground",
            "heading_deg": ac.get("track", ac.get("true_heading")),
            "speed_ms": round(ac["gs"] * KT_TO_MS, 1) if isinstance(ac.get("gs"), (int, float)) else None,
            "vertical_rate_ms": round(ac["baro_rate"] * FT_TO_M / 60, 1)
            if isinstance(ac.get("baro_rate"), (int, float)) else None,
            "type": ac.get("t"), "registration": ac.get("r"), "category": ac.get("category"),
            "squawk": ac.get("squawk"), "emergency": ac.get("emergency") if ac.get("emergency") != "none" else None,
            "military": bool((ac.get("dbFlags") or 0) & 1),
            "nac_p": nac_p, "gnss_degraded": isinstance(nac_p, int) and nac_p < 8,
            "seen_pos_s": ac.get("seen_pos"),
        })
    return out


def track_points(items: list[dict], at: str, source: str = "adsb.lol") -> list[TrackPoint]:
    return [TrackPoint("aircraft", i["id"], at, i["lat"], i["lon"], source, i["alt_m"], i["heading_deg"],
                       i["speed_ms"]) for i in items]


def in_box(item: dict, box: tuple[float, float, float, float]) -> bool:
    w, s, e, n = box
    return s <= item["lat"] <= n and w <= item["lon"] <= e

"""Aeropuertos: normalización pura (sin E/S) de OurAirports y de los METAR de aviationweather.gov."""

import csv
import io

from dash_core.sdk import from_epoch

KT_MS = 0.514444           # nudo → m/s
SM_M = 1609.344            # milla terrestre → m
FT_M = 0.3048
KINDS = {"large_airport": "grande", "medium_airport": "mediano"}


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_airports(text: str, country: str = "ES") -> list[dict]:
    """CSV de OurAirports → aeropuertos grandes y medianos del país con código OACI."""
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        icao = (row.get("gps_code") or "").strip().upper()
        lat, lon = _num(row.get("latitude_deg")), _num(row.get("longitude_deg"))
        if row.get("iso_country") != country or row.get("type") not in KINDS or not icao or lat is None or lon is None:
            continue
        elev = _num(row.get("elevation_ft"))
        out.append({"icao": icao, "iata": (row.get("iata_code") or "").strip() or None, "name": row["name"],
                    "city": (row.get("municipality") or "").strip() or None, "kind": KINDS[row["type"]],
                    "lat": lat, "lon": lon, "elevation_m": round(elev * FT_M) if elev is not None else None,
                    "scheduled": row.get("scheduled_service") == "yes"})
    return sorted(out, key=lambda a: a["icao"])


def _visibility_m(value) -> float | None:
    """«6+» es «seis millas o más» (10 km en la práctica); un número son millas terrestres."""
    if isinstance(value, str) and value.endswith("+"):
        value = value[:-1]
    miles = _num(value)
    return None if miles is None else round(miles * SM_M)


def parse_metar(reports: list[dict]) -> dict[str, dict]:
    """JSON de aviationweather.gov → {OACI: observación en unidades SI}, la más reciente de cada estación."""
    out: dict[str, dict] = {}
    for r in reports:
        icao, obs = r.get("icaoId"), r.get("obsTime")
        if not icao or not isinstance(obs, int | float):
            continue
        wdir = _num(r.get("wdir"))                       # «VRB» (viento variable) → null
        wspd, gust = _num(r.get("wspd")), _num(r.get("wgst"))
        item = {"icao": icao, "observed_at": from_epoch(obs), "temp_c": _num(r.get("temp")),
                "dewpoint_c": _num(r.get("dewp")), "wind_dir_deg": wdir,
                "wind_ms": round(wspd * KT_MS, 1) if wspd is not None else None,
                "gust_ms": round(gust * KT_MS, 1) if gust is not None else None,
                "visibility_m": _visibility_m(r.get("visib")), "pressure_hpa": _num(r.get("altim")),
                "category": r.get("fltCat") or None, "sky": r.get("cover") or None, "raw": r.get("rawOb")}
        if icao not in out or item["observed_at"] > out[icao]["observed_at"]:
            out[icao] = item
    return out


def join(airports: list[dict], metars: dict[str, dict]) -> list[dict]:
    """Aeropuerto + su último METAR (`metar` = null si la estación no ha informado)."""
    return [{**a, "metar": metars.get(a["icao"])} for a in airports]

"""Normalización pura del addon fm_emisores: emisores de FM del Ministerio para la Transformación Digital.

El Ministerio publica un .xls por comunidad (FM local y FM municipal; verificado el 29-10-2026: 37 ficheros, 3.240
filas, las mismas 13 columnas salvo «Localidad»/«Municipio»). Cada fila es una frecuencia en un emplazamiento, con
coordenadas en grados, minutos y segundos pegados («000W2800» = 0°28′00″ O, «38N4000» = 38°40′00″ N). No trae nombre
de emisora ni titular. `tools/fm_directorio.py` descarga los ficheros y genera data/emisores.json con esto; el addon
no usa la red.
"""

import hashlib
import math
import re
from typing import Any

_COORD = re.compile(r"^(\d{2,3})([EWNS])(\d{2})(\d{2})$")
_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")
COLUMNS = ("Provincia", "F-MHz", "Longitud", "Latitud")


def xls_links(page: str) -> list[str]:
    """Enlaces a los .xls de una página del Ministerio (los nombres no siguen un patrón: se toman de la página)."""
    return sorted(set(re.findall(r'href="([^"]+\.xls)"', page, re.I)))


def read_xls(content: bytes) -> list[list[Any]]:
    """Primera hoja de un .xls → filas. Necesita xlrd (dependencia opcional del addon)."""
    import xlrd
    sheet = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
    return [sheet.row_values(i) for i in range(sheet.nrows)]


def parse_coord(text: Any) -> float | None:
    """«000W2800» → -0.46667; «38N4000» → 38.66667. None si no cumple el formato o los minutos no son válidos."""
    m = _COORD.match(str(text).strip())
    if not m:
        return None
    deg, hemi, mins, secs = m.groups()
    if int(mins) >= 60 or int(secs) >= 60:
        return None
    value = int(deg) + int(mins) / 60 + int(secs) / 3600
    return round(-value if hemi in "WS" else value, 5)


def parse_quantity(text: Any, unit_factors: dict[str, float]) -> float | None:
    """«0,497  kW» → 497.0 con {'kw': 1000, 'w': 1}; «840 m» → 840.0 con {'m': 1}. Sin unidad se toma la primera
    del diccionario (hay filas con «2» a secas); con una unidad desconocida, None."""
    s = str(text).strip()
    m = _NUM.search(s)
    if not m:
        return None
    value = float(m.group().replace(",", "."))
    unit = s[m.end():].strip().lower()
    if unit in unit_factors:
        return round(value * unit_factors[unit], 3)
    return round(value * unit_factors[next(iter(unit_factors))], 3) if not unit else None


def parse_sheet(rows: list[list[Any]]) -> tuple[list[dict[str, Any]], int]:
    """Filas de una hoja → ([{province, locality, mhz, lat, lon, altitude_m, antenna_m, erp_w, polarization,
    directional}], filas descartadas por coordenadas inválidas)."""
    header = next((i for i, r in enumerate(rows) if all(c in [str(x).strip() for x in r] for c in COLUMNS)), None)
    if header is None:
        return [], 0
    names = [str(c).strip() for c in rows[header]]
    place = "Localidad" if "Localidad" in names else "Municipio"
    col = {n: names.index(n) for n in (*COLUMNS, place, "Cota", "Ant", "p.r.a.H", "p.r.a.V", "P", "D") if n in names}
    power = {"kw": 1000.0, "w": 1.0}
    out, dropped = [], 0
    for r in rows[header + 1:]:
        if len(r) <= max(col.values()) or not isinstance(r[col["F-MHz"]], (int, float)):
            continue
        lat, lon = parse_coord(r[col["Latitud"]]), parse_coord(r[col["Longitud"]])
        if lat is None or lon is None or not (26 <= lat <= 45 and -20 <= lon <= 6):
            dropped += 1
            continue
        watts = [parse_quantity(r[col[k]], power) for k in ("p.r.a.H", "p.r.a.V") if k in col]
        watts = [v for v in watts if v]

        text = {k: str(r[i]).strip() for k, i in col.items()}
        out.append({"province": text["Provincia"], "locality": text[place], "mhz": float(r[col["F-MHz"]]),
                    "lat": lat, "lon": lon,
                    "altitude_m": parse_quantity(r[col["Cota"]], {"m": 1.0}) if "Cota" in col else None,
                    "antenna_m": parse_quantity(r[col["Ant"]], {"m": 1.0}) if "Ant" in col else None,
                    "erp_w": max(watts) if watts else None, "polarization": text.get("P") or None,
                    "directional": text.get("D") == "D"})
    return out, dropped


def site_id(province: str, lat: float, lon: float) -> str:
    return "fm" + hashlib.sha1(f"{province}|{lat:.4f}|{lon:.4f}".encode()).hexdigest()[:8]


def group_sites(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Una fila por frecuencia → un punto por emplazamiento con su lista de frecuencias."""
    sites: dict[str, dict[str, Any]] = {}
    for r in rows:
        sid = site_id(r["province"], r["lat"], r["lon"])
        s = sites.setdefault(sid, {"id": sid, "province": r["province"], "locality": r["locality"], "lat": r["lat"],
                                   "lon": r["lon"], "altitude_m": r["altitude_m"], "antenna_m": r["antenna_m"],
                                   "frequencies": []})
        f = {"mhz": r["mhz"], "erp_w": r["erp_w"], "polarization": r["polarization"], "directional": r["directional"]}
        if f not in s["frequencies"]:
            s["frequencies"].append(f)
    for s in sites.values():
        s["frequencies"].sort(key=lambda f: f["mhz"])
        s["max_erp_w"] = max((f["erp_w"] or 0 for f in s["frequencies"]), default=0) or None
    return sorted(sites.values(), key=lambda s: (s["province"], s["locality"], s["id"]))


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def nearest(sites: list[dict[str, Any]], lat: float, lon: float, radius_km: float, limit: int) -> list[dict[str, Any]]:
    rows = []
    for s in sites:
        d = distance_km(lat, lon, s["lat"], s["lon"])
        if d <= radius_km:
            rows.append({**s, "distance_km": round(d, 1)})
    return sorted(rows, key=lambda r: r["distance_km"])[:limit]

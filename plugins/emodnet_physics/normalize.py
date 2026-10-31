"""Normalización pura de tabledap JSON. Conserva fecha, datum y calidad originales."""

import json
import math
from datetime import datetime
from urllib.parse import quote

from dash_core.sdk import iso, parse_iso

DATASET = "ERD_EP_SLEV_NRT_60m"
BASE = "https://erddap.emodnet-physics.eu/erddap/tabledap/" + DATASET
COLUMNS = ("PLATFORMCODE", "SOURCE", "SENSOR", "time", "TIME_QC", "latitude", "longitude",
           "POSITION_QC", "SLEV", "SLEV_QC")
UNITS = {"time": "UTC", "latitude": "degrees_north", "longitude": "degrees_east", "SLEV": "m"}
WINDOW_S = 48 * 3600
FRESH_S = 2 * 3600


def finite(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and abs(value) < 1e30 else None


def quality(value) -> str:
    # Flags de la colección: 0 sin QC, 1 bueno, 2 probablemente bueno, 3/4 malo,
    # 5 cambiado, 6 no usado, 7 nominal, 8 interpolado, 9 ausente.
    if type(value) is int and value == 1:
        return "good"
    if type(value) is int and value == 2:
        return "probably_good"
    if value is None or (type(value) is int and value == 0):
        return "unchecked"
    return "rejected"


def normalize(payload: dict, now: datetime) -> tuple[list[dict], int]:
    """Última muestra por proveedor/plataforma/sensor, sin inventar nombres ni datums.

    Un cambio de esquema/unidad falla la ingesta completa. Una fila inválida se cuenta
    y se descarta; una medición mala conserva el punto y la fecha con valor null.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("table"), dict):
        raise ValueError("Respuesta sin tabla ERDDAP")
    table = payload["table"]
    columns, units, rows = (table.get(k) for k in ("columnNames", "columnUnits", "rows"))
    if (not isinstance(columns, list) or not all(isinstance(c, str) for c in columns)
            or len(set(columns)) != len(columns) or not set(COLUMNS) <= set(columns)
            or not isinstance(units, list) or len(units) != len(columns) or not isinstance(rows, list)):
        raise ValueError("Esquema ERDDAP inesperado")
    unit_map = dict(zip(columns, units, strict=True))
    if any(unit_map[k] != v for k, v in UNITS.items()):
        raise ValueError("Unidades ERDDAP inesperadas")
    if len(rows) > 5000:
        raise ValueError("Demasiadas estaciones en la respuesta")
    latest: dict[str, dict] = {}
    rejected = 0
    for values in rows:
        if not isinstance(values, list) or len(values) != len(columns):
            rejected += 1
            continue
        r = dict(zip(columns, values, strict=True))
        platform, provider, sensor = (r[k] for k in ("PLATFORMCODE", "SOURCE", "SENSOR"))
        lat, lon = finite(r["latitude"]), finite(r["longitude"])
        try:
            if not isinstance(r["time"], str) or not r["time"].endswith("Z"):
                raise ValueError("Instante UTC ausente")
            observed = parse_iso(r["time"])
        except (ValueError, TypeError, OverflowError):
            rejected += 1
            continue
        if (not isinstance(platform, str) or not platform.strip()
                or not isinstance(provider, str) or not provider.strip() or not isinstance(sensor, str)
                or any(len(s) > 160 for s in (platform, provider, sensor))
                or lat is None or lon is None or not (27 <= lat <= 44.5 and -19 <= lon <= 5)
                or observed > now or quality(r["TIME_QC"]) == "rejected"
                or quality(r["POSITION_QC"]) == "rejected"):
            rejected += 1
            continue
        key = ":".join(quote(s, safe="") for s in (provider, platform, sensor))
        value = finite(r["SLEV"])
        qc = quality(r["SLEV_QC"])
        if qc == "rejected":
            value = None
        query = "&".join(k + "=" + quote(json.dumps(v), safe="") for k, v in
                         (("PLATFORMCODE", platform), ("SOURCE", provider), ("SENSOR", sensor)))
        row = {"id": key, "platform": platform, "provider": provider, "sensor": sensor,
               "lat": lat, "lon": lon, "observed_at": iso(observed), "sea_level_m": value,
               "quality": qc, "qc": {k: r[k] if type(r[k]) is int else None
                                      for k in ("TIME_QC", "POSITION_QC", "SLEV_QC")},
               "datum": "Referencia local de la estación (no especificada en esta colección)",
               "url": BASE + ".htmlTable?" + ",".join(COLUMNS) + "&" + query + "&time=" + iso(observed),
               "dataset": DATASET}
        if key not in latest or row["observed_at"] > latest[key]["observed_at"]:
            latest[key] = row
    return sorted(latest.values(), key=lambda r: r["id"]), rejected


def with_age(row: dict, now: datetime) -> dict:
    age = max(0, int((now - parse_iso(row["observed_at"])).total_seconds()))
    status = "fresh" if age <= FRESH_S else "stale" if age <= WINDOW_S else "expired"
    return {**row, "age_s": age, "status": status}

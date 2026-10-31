"""Normalización pura (sin E/S) de los CSV de fuegos activos VIIRS de NASA FIRMS."""

import csv
import io

from dash_core.sdk import Event, iso, parse_iso

# Zonas de interés (las mismas que la "Zona prioritaria España" del mapa), con margen
BOXES = {
    "peninsula_baleares": (-10.5, 35.0, 5.0, 44.5),
    "canarias": (-18.5, 27.3, -13.0, 29.6),
}
SATELLITES = {"N20": "NOAA-20", "N21": "NOAA-21", "N": "S-NPP"}


def _in_boxes(lat: float, lon: float, boxes) -> bool:
    return any(w <= lon <= e and s <= lat <= n for w, s, e, n in boxes)


def _num(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_active_fires(text: str, source: str = "firms",
                            boxes: dict[str, tuple] | None = None) -> tuple[list[Event], int]:
    """CSV de FIRMS -> (eventos dentro de las zonas, filas leídas)."""
    zones = list((boxes or BOXES).values())
    events, read = [], 0
    for row in csv.DictReader(io.StringIO(text)):
        read += 1
        lat, lon = _num(row.get("latitude")), _num(row.get("longitude"))
        if lat is None or lon is None or not _in_boxes(lat, lon, zones):
            continue
        date, hhmm = row.get("acq_date", ""), (row.get("acq_time") or "").zfill(4)
        try:
            started = iso(parse_iso(f"{date}T{hhmm[:2]}:{hhmm[2:]}:00Z"))
        except ValueError:
            continue
        sat = row.get("satellite", "")
        frp = _num(row.get("frp"))
        events.append(Event(
            source=source,
            external_id=f"{sat}:{started}:{lat:.5f},{lon:.5f}",
            type="fire",
            started_at=started,
            lat=lat, lon=lon,
            title=f"Foco de calor VIIRS {SATELLITES.get(sat, sat)}" + (f" ({frp:.1f} MW)" if frp is not None else ""),
            magnitude=frp, magnitude_unit="MW (FRP)",
            properties={
                "satellite": SATELLITES.get(sat, sat), "instrument": "VIIRS", "confidence": row.get("confidence"),
                "daynight": row.get("daynight"), "bright_ti4_k": _num(row.get("bright_ti4")),
                "bright_ti5_k": _num(row.get("bright_ti5")), "scan_km": _num(row.get("scan")),
                "track_km": _num(row.get("track")), "version": row.get("version"),
            },
        ))
    return events, read

"""Normalización pura de mareógrafos (sin E/S): lista de estaciones y filas de nivel de la COI/VLIZ → registros."""

from datetime import UTC, datetime, timedelta
from math import asin, cos, radians, sin, sqrt

STEP_MIN = 10                  # la serie se guarda cada 10 min (la fuente da 1 por minuto)
MAX_ABS_M = 30.0               # un nivel mayor es un dato roto (las mareas españolas no pasan de unos 5 m)
STALE_AFTER_H = 3              # sin dato nuevo en este tiempo, la estación se marca «sin datos recientes»
TREND_WINDOW_MIN = 60


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(a))


def parse_time(text: str) -> datetime:
    """`2026-10-26 06:10:00` (UTC, con o sin fracción) → datetime con zona."""
    return datetime.fromisoformat(text.strip().replace("T", " ")[:19]).replace(tzinfo=UTC)


def pick_stations(listing: list[dict]) -> list[dict]:
    """Estaciones de España con sensor de nivel, sin repetir código (la lista repite una fila por organismo)."""
    seen: dict[str, dict] = {}
    for s in listing:
        code = s.get("Code")
        if s.get("country") != "ESP" or not code or not s.get("sensor") or s.get("Lat") is None:
            continue
        seen.setdefault(code, s)
    return list(seen.values())


def series(rows: list[dict], sensor: str) -> list[tuple[datetime, float]]:
    """Filas del sensor → [(instante, nivel m)] cada `STEP_MIN`, de más antigua a más reciente.

    Descarta valores nulos o fuera de rango. Conserva siempre el último valor, aunque no caiga en el paso."""
    pts = []
    for r in rows:
        v = r.get("slevel")
        if r.get("sensor") != sensor or not isinstance(v, int | float) or abs(v) > MAX_ABS_M:
            continue
        try:
            pts.append((parse_time(r["stime"]), float(v)))
        except (KeyError, ValueError):
            continue
    pts.sort()
    if not pts:
        return []
    out = [p for p in pts if p[0].minute % STEP_MIN == 0 and p[0].second == 0]
    if out[-1:] != [pts[-1]]:
        out.append(pts[-1])
    return out


def station_record(st: dict, rows: list[dict], now: datetime) -> dict | None:
    """Registro de una estación, o None si no trae ningún dato válido en la ventana."""
    pts = series(rows, st["sensor"])
    if not pts:
        return None
    last_at, last = pts[-1]
    ref = last_at - timedelta(minutes=TREND_WINDOW_MIN)
    earlier = min(pts, key=lambda p: abs((p[0] - ref).total_seconds()))
    trend = None
    if abs((earlier[0] - ref).total_seconds()) <= 15 * 60 and earlier[0] < last_at:
        hours = (last_at - earlier[0]).total_seconds() / 3600
        trend = round((last - earlier[1]) / hours, 3)
    age_s = max(0, int((now - last_at).total_seconds()))
    word = None if trend is None else ("subiendo" if trend > 0.02 else "bajando" if trend < -0.02 else "estable")
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    return {
        "code": st["Code"].lower(), "name": st["Location"].strip(), "lat": st["Lat"], "lon": st["Lon"],
        "sensor": st["sensor"], "kind": st.get("type"), "unit": "m",
        "level_m": round(last, 3), "observed_at": last_at.strftime(stamp), "age_s": age_s,
        "stale": age_s > STALE_AFTER_H * 3600, "trend_m_h": trend, "trend": word,
        "min_24h": round(min(v for _, v in pts), 3), "max_24h": round(max(v for _, v in pts), 3),
        "link": f"https://www.ioc-sealevelmonitoring.org/station.php?code={st['Code']}",
        "series": [[t.strftime(stamp), round(v, 3)] for t, v in pts],
    }

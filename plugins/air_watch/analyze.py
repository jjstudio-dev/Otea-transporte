"""Análisis de la lista de aviones en vivo (puro, sin E/S): emergencias, interferencia GNSS, picos militares,
aviones que dan vueltas y clasificación del tipo de vuelo.

Los aviones llegan normalizados por las fuentes (adsb-lol hoy; airplanes.live o un receptor propio después):
id, lat, lon, alt_m (barométrica, sobre el nivel del mar), on_ground, heading_deg, speed_ms, type (ICAO),
category (ADS-B: A1 ligero … A7 helicóptero), squawk, emergency, military y gnss_degraded (NACp < 8).

Límites: la altura sobre el terreno es aproximada (altitud barométrica menos la cota de la ubicación más
cercana), y detectar pasadas de fumigación exige puntos cada pocos minutos (receptor propio o airplanes.live);
con el cupo de adsb.lol (un sondeo cada ~11 min) solo se clasifica por tipo, altura y velocidad.
"""

import math
import statistics
from collections import deque
from datetime import datetime

SQUAWKS = {   # código -> (motivo, severidad CAP, nivel)
    "7500": ("interferencia ilícita (7500)", "severe", "red"),
    "7700": ("emergencia general (7700)", "moderate", "orange"),
    "7600": ("fallo de radio (7600)", "minor", "yellow"),
}
# Tipos ICAO de aviones agrícolas y de extinción frecuentes en España (lista orientativa: amplíala si hace falta)
WORK_TYPES = {"AT3T": "Air Tractor AT-301", "AT5T": "Air Tractor AT-502", "AT6T": "Air Tractor AT-602",
              "AT8T": "Air Tractor AT-802", "CL2P": "Canadair CL-215", "CL2T": "Canadair CL-215T/CL-415",
              "M18": "PZL M-18 Dromader", "G164": "Grumman Ag Cat"}
LIGHT_CATEGORIES = {"A1", "A2", "A7", None}
LOW_AGL_M = 450
CRUISE_AGL_M = 7000
HISTORY_S = 3 * 3600


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1.0, a)))


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


# ------------------------------------------------------------------ emergencias
def emergencies(items: list[dict]) -> list[dict]:
    """Aviones con squawk de emergencia (o el campo emergency de ADS-B)."""
    out = []
    for i in items:
        code = str(i.get("squawk") or "")
        if code in SQUAWKS:
            reason, severity, level = SQUAWKS[code]
        elif i.get("emergency"):
            reason, severity, level = f"emergencia declarada ({i['emergency']})", "moderate", "orange"
        else:
            continue
        out.append({**i, "reason": reason, "severity": severity, "level": level, "code": code or None})
    return out


# ------------------------------------------------------------------ interferencia GNSS (método GPSJam)
def gnss_cells(items: list[dict], *, cell_deg: float = 1.0, min_degraded: int = 3,
               min_ratio: float = 0.3) -> list[dict]:
    """Celdas de cell_deg° donde una parte grande de los aviones en vuelo tiene la posición degradada."""
    cells: dict[tuple[int, int], list[dict]] = {}
    for i in items:
        if i.get("on_ground") or i.get("nac_p") is None:
            continue
        cells.setdefault((math.floor(i["lat"] / cell_deg), math.floor(i["lon"] / cell_deg)), []).append(i)
    out = []
    for (cy, cx), group in cells.items():
        bad = sum(1 for i in group if i.get("gnss_degraded"))
        if bad >= min_degraded and bad / len(group) >= min_ratio:
            out.append({"cell": f"{cy}:{cx}", "lat": (cy + 0.5) * cell_deg, "lon": (cx + 0.5) * cell_deg,
                        "size_deg": cell_deg, "degraded": bad, "total": len(group),
                        "ratio": round(bad / len(group), 2)})
    return sorted(out, key=lambda c: -c["ratio"])


# ------------------------------------------------------------------ picos militares
def military_surge(count: int, baseline: list[float], *, min_samples: int = 7) -> dict | None:
    """Pico si hay al menos el doble de lo normal a esa hora (mediana) y 4 aviones más; None sin base suficiente."""
    if len(baseline) < min_samples:
        return None
    median = statistics.median(baseline)
    surge = count >= max(4, 2 * median, median + 4)
    return {"count": count, "median": median, "samples": len(baseline), "surge": surge}


# ------------------------------------------------------------------ historial por avión
class History:
    """Últimas posiciones de cada avión (en memoria, HISTORY_S) para patrones de vuelo."""

    def __init__(self) -> None:
        self.points: dict[str, deque] = {}
        self.meta: dict[str, dict] = {}

    def update(self, items: list[dict], at: str) -> None:
        t = _ts(at)
        for i in items:
            pts = self.points.setdefault(i["id"], deque(maxlen=400))
            if not pts or pts[-1]["t"] < t:
                pts.append({"t": t, "lat": i["lat"], "lon": i["lon"], "alt_m": i.get("alt_m"),
                            "heading": i.get("heading_deg"), "speed": i.get("speed_ms"), "ground": i.get("on_ground")})
            self.meta[i["id"]] = i
        for key in [k for k, p in self.points.items() if p and p[-1]["t"] < t - HISTORY_S]:
            self.points.pop(key, None)
            self.meta.pop(key, None)


def loitering(points: list[dict], *, min_minutes: int = 45, radius_km: float = 25) -> dict | None:
    """Avión en vuelo que lleva min_minutes dentro de un círculo de radius_km (vigilancia, búsqueda, extinción…)."""
    air = [p for p in points if not p.get("ground")]
    if len(air) < 4 or air[-1]["t"] - air[0]["t"] < min_minutes * 60:
        return None
    clat = sum(p["lat"] for p in air) / len(air)
    clon = sum(p["lon"] for p in air) / len(air)
    spread = max(km(clat, clon, p["lat"], p["lon"]) for p in air)
    if spread > radius_km:
        return None
    return {"lat": round(clat, 4), "lon": round(clon, 4), "radius_km": round(spread, 1),
            "minutes": round((air[-1]["t"] - air[0]["t"]) / 60)}


def reversals(points: list[dict], *, max_gap_s: int = 180) -> int:
    """Cambios de rumbo de 150–210° entre puntos seguidos (pasadas de ida y vuelta). Solo con datos densos."""
    n = 0
    for a, b in zip(points, points[1:], strict=False):
        if b["t"] - a["t"] > max_gap_s or a.get("heading") is None or b.get("heading") is None:
            continue
        diff = abs((b["heading"] - a["heading"] + 180) % 360 - 180)
        n += diff >= 150
    return n


def classify(item: dict, points: list[dict], ground_m: float | None) -> dict:
    """Tipo de vuelo probable con sus motivos. Nunca afirma: son pistas para revisar con los datos."""
    agl = None if item.get("alt_m") is None else item["alt_m"] - (ground_m or 0)
    reasons = []
    light = item.get("category") in LIGHT_CATEGORIES
    if item.get("military"):
        role = "militar"
        reasons.append("marcado como militar en la base de datos de la red ADS-B")
    elif item.get("type") in WORK_TYPES:
        role = "agrícola o extinción"
        reasons.append(f"tipo {WORK_TYPES[item['type']]}")
    elif item.get("category") == "A7":
        role = "helicóptero"
        reasons.append("categoría ADS-B de helicóptero")
    elif agl is not None and agl > CRUISE_AGL_M:
        role = "crucero"
        reasons.append(f"{agl / 1000:.1f} km sobre el terreno")
    else:
        role = "otros"
    low = (not item.get("on_ground") and agl is not None and agl <= LOW_AGL_M and light)
    if low:
        reasons.append(f"vuela bajo: ~{max(0, agl):.0f} m sobre el terreno")
        if role == "otros":
            role = "vuelo bajo"
    dense = [p for p in points if p["t"] >= points[-1]["t"] - 1800] if points else []
    turns = reversals(dense)
    if low and turns >= 3:
        spread = max(km(dense[0]["lat"], dense[0]["lon"], p["lat"], p["lon"]) for p in dense)
        if spread <= 8:
            role = "pasadas paralelas"
            reasons.append(f"{turns} giros de ida y vuelta en {spread:.1f} km (patrón de tratamiento aéreo)")
    return {"role": role, "agl_m": None if agl is None else round(agl), "low": low, "reasons": reasons,
            "dense": len(dense) >= 6}

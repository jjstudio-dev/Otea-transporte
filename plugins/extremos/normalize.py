"""Cálculo puro del addon extremos: calor y frío anómalos frente a la climatología de cada ubicación.

Climatología: máximas y mínimas diarias del reanálisis ERA5 de 1991 a 2020 (la normal de la OMM), por día del
año con una ventana de ±7 días (unos 450 valores por percentil). Se compara con la previsión diaria de los
próximos días. Los umbrales siguen la idea de AEMET (percentiles locales) pero son propios: no son avisos oficiales.
"""

from datetime import date, timedelta
from typing import Any

NORMAL = (1991, 2020)
WINDOW_DAYS = 7
PCTS = (5, 10, 95, 99)


def percentile(values: list[float], p: float) -> float | None:
    """Percentil con interpolación lineal (como numpy, method="linear")."""
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 2)


def climatology(series: list[list], days: list[date]) -> dict[str, dict[str, float | None]]:
    """{día: {"p5": valor, "p10", "p95", "p99"}} para los días pedidos, con la serie diaria de la normal."""
    by_doy: dict[int, list[float]] = {}
    for t, v in series:
        d = date.fromisoformat(t[:10])
        if v is None or not (NORMAL[0] <= d.year <= NORMAL[1]):
            continue
        by_doy.setdefault(d.timetuple().tm_yday, []).append(v)
    out = {}
    for d in days:
        doy = d.timetuple().tm_yday
        vals = [v for k in range(-WINDOW_DAYS, WINDOW_DAYS + 1)
                for v in by_doy.get((doy - 1 + k) % 366 + 1, [])]
        out[d.isoformat()] = {f"p{p}": percentile(vals, p) for p in PCTS} if len(vals) >= 100 else {}
    return out


def episodes(days: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Episodios en la previsión: [{kind, level, start, end, days, peak}].

    days = [{date, max, min, p95_max, p99_max, p5_min, p10_min}] en orden. Reglas:
    - calor: máxima ≥ p95 → amarillo; 3 días seguidos o más → naranja; algún día ≥ p99 y ≥ 40 °C → rojo.
    - frío: mínima ≤ p5 → amarillo; 3 días seguidos o más → naranja.
    - noches tórridas: mínima ≥ 25 °C → amarillo; noches tropicales (≥ 20 °C) 3 seguidas → amarillo.
    - helada poco habitual: mínima ≤ 0 °C cuando el p10 de la fecha está por encima de 0 °C → amarillo.
    """
    out: list[dict[str, Any]] = []

    def runs(test) -> list[list[dict]]:
        groups, cur = [], []
        for d in days:
            if test(d):
                cur.append(d)
            elif cur:
                groups.append(cur)
                cur = []
        if cur:
            groups.append(cur)
        return groups

    for g in runs(lambda d: d["max"] is not None and d.get("p95_max") is not None and d["max"] >= d["p95_max"]):
        peak = max(x["max"] for x in g)
        red = any(x.get("p99_max") is not None and x["max"] >= x["p99_max"] and x["max"] >= 40 for x in g)
        out.append({"kind": "heat", "level": "red" if red else "orange" if len(g) >= 3 else "yellow",
                    "start": g[0]["date"], "end": g[-1]["date"], "days": len(g), "peak": peak})
    for g in runs(lambda d: d["min"] is not None and d.get("p5_min") is not None and d["min"] <= d["p5_min"]):
        out.append({"kind": "cold", "level": "orange" if len(g) >= 3 else "yellow", "start": g[0]["date"],
                    "end": g[-1]["date"], "days": len(g), "peak": min(x["min"] for x in g)})
    for g in runs(lambda d: d["min"] is not None and d["min"] >= 25):
        out.append({"kind": "torrid_nights", "level": "yellow", "start": g[0]["date"], "end": g[-1]["date"],
                    "days": len(g), "peak": max(x["min"] for x in g)})
    for g in runs(lambda d: d["min"] is not None and 20 <= d["min"] < 25):
        if len(g) >= 3:
            out.append({"kind": "tropical_nights", "level": "yellow", "start": g[0]["date"], "end": g[-1]["date"],
                        "days": len(g), "peak": max(x["min"] for x in g)})
    for g in runs(lambda d: d["min"] is not None and d["min"] <= 0 and (d.get("p10_min") or -99) > 0):
        out.append({"kind": "frost", "level": "yellow", "start": g[0]["date"], "end": g[-1]["date"],
                    "days": len(g), "peak": min(x["min"] for x in g)})
    return out


TITLES = {"heat": "Calor anómalo", "cold": "Frío anómalo", "torrid_nights": "Noches tórridas (≥ 25 °C)",
          "tropical_nights": "Noches tropicales seguidas (≥ 20 °C)", "frost": "Helada poco habitual"}


def title(ep: dict[str, Any]) -> str:
    base = TITLES[ep["kind"]]
    if ep["kind"] == "heat" and ep["days"] >= 3:
        base = "Episodio de calor (como una ola de calor local)"
    if ep["kind"] == "cold" and ep["days"] >= 3:
        base = "Episodio de frío (como una ola de frío local)"
    what = "mínima" if ep["kind"] in ("cold", "frost") else "máxima"
    return f"Previsión de {base[0].lower()}{base[1:]}: {what} de {ep['peak']:.0f} °C"


def next_days(today: date, n: int) -> list[date]:
    return [today + timedelta(days=k) for k in range(n)]

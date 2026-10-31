"""Cálculo puro del addon nowcast: cuándo empieza a llover y cuánto, con la previsión cada 15 minutos."""

from datetime import datetime
from typing import Any

from dash_core.sdk import norm_iso, parse_iso

WET_MM = 0.1            # en 15 minutos: por debajo se considera seco


def points(raw: dict[str, Any]) -> list[list]:
    m = raw.get("minutely_15") or {}
    return [[norm_iso(t), v] for t, v in zip(m.get("time", []), m.get("precipitation", []), strict=False)]


def outlook(pts: list[list], now: datetime) -> dict[str, Any]:
    """{raining, starts_in_min, mm_1h, mm_3h, peak_mm_h} desde `now`, o vacío si no hay datos."""
    ahead = [(parse_iso(t), v or 0.0) for t, v in pts if v is not None and parse_iso(t) >= now.replace(second=0)]
    if not ahead:
        return {"status": "no_data"}
    first_wet = next(((t, v) for t, v in ahead if v >= WET_MM), None)
    in_1h = [v for t, v in ahead if (t - now).total_seconds() <= 3600]
    in_3h = [v for t, v in ahead if (t - now).total_seconds() <= 3 * 3600]
    starts = None if first_wet is None else max(0, round((first_wet[0] - now).total_seconds() / 60))
    return {"status": "ok", "raining": bool(first_wet and starts <= 15), "starts_in_min": starts,
            "mm_1h": round(sum(in_1h), 1), "mm_3h": round(sum(in_3h), 1),
            "peak_mm_h": round(max((v for _, v in ahead), default=0.0) * 4, 1)}


def level(o: dict[str, Any]) -> str | None:
    """Amarillo si empieza a llover en la próxima hora con 1 mm o más; naranja ≥ 10 mm/h; rojo ≥ 30 mm/h."""
    if o.get("status") != "ok" or o.get("starts_in_min") is None or o["starts_in_min"] > 60:
        return None
    if o["peak_mm_h"] >= 30:
        return "red"
    if o["peak_mm_h"] >= 10:
        return "orange"
    return "yellow" if o["mm_1h"] >= 1 else None

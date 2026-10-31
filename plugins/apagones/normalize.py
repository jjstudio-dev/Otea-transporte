"""Cálculo puro del addon apagones: caída brusca de la demanda eléctrica (REE) y cortes de Internet (IODA)."""

import unicodedata
from datetime import datetime
from typing import Any

from dash_core.sdk import from_epoch, parse_iso

DROP_ORANGE = 0.15
DROP_RED = 0.30
ONGOING_S = 1800          # un corte de IODA cuenta como «en curso» si terminó hace menos de media hora


def demand_drop(observed: list[dict], forecast: list[dict]) -> dict[str, Any] | None:
    """Último dato real de demanda frente a la previsión de REE para esa misma hora: {at, real, prevista, caida}."""
    if not observed:
        return None
    last = observed[-1]
    prev = {p["t"]: p["v"] for p in forecast}
    expected = prev.get(last["t"])
    if not expected or last["v"] is None:
        return None
    return {"at": last["t"], "real_w": last["v"], "expected_w": expected, "drop": round(1 - last["v"] / expected, 3)}


def drop_level(d: dict[str, Any] | None) -> str | None:
    if not d:
        return None
    return "red" if d["drop"] >= DROP_RED else "orange" if d["drop"] >= DROP_ORANGE else None


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


def ioda_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for e in payload.get("data") or []:
        start = int(e["start"])
        out.append({"region": e.get("location_name"), "code": e.get("location"), "start": from_epoch(start),
                    "end": from_epoch(start + int(e.get("duration") or 0)), "source": e.get("datasource"),
                    "score": round(float(e.get("score") or 0))})
    return out


def ongoing(events: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    return [e for e in events if (now - parse_iso(e["end"])).total_seconds() <= ONGOING_S]


def matches(region: str | None, loc: dict[str, Any]) -> bool:
    """¿La provincia de IODA es la de la ubicación? Por nombre (la ubicación suele llamarse como su capital)."""
    r = _fold(region or "")
    return bool(r) and any(r == _fold(loc.get(k) or "") or r in _fold(loc.get(k) or "").split()
                           for k in ("name", "admin1"))

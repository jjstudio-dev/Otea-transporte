"""Avisos oficiales (motor C-CAP): los que guardan los plugins de avisos (Meteoalarm, AEMET…)."""

from collections import Counter
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from dash_core.envelope import envelope
from dash_core.responses import Alerts, ok
from dash_core.store.models import SEVERITIES

from ._common import csv_param, freshness, iso_param

router = APIRouter(tags=["alerts"])   # read:alerts

Severity = Literal[SEVERITIES]  # type: ignore[valid-type]


@router.get("/alerts", responses=ok(Alerts))
async def alerts(request: Request, at: str | None = None, sources: str | None = None,
                 min_severity: Severity | None = None, hazards: str | None = None,
                 geocode: Annotated[str | None, Query(max_length=40)] = None, include_inactive: bool = False,
                 limit: Annotated[int, Query(ge=1, le=5000)] = 1000):
    """Avisos vigentes (o en el instante `at`) del más grave al menos grave. `geocode` filtra por zona
    (p. ej. EMMA_ID `ES072`); `include_inactive` añade los caducados y sustituidos."""
    rows = await request.app.state.store.query_alerts(
        active_at=iso_param(at, "at"), sources=csv_param(sources), min_severity=min_severity,
        hazards=csv_param(hazards), geocode=geocode, include_inactive=include_inactive, limit=limit)
    srcs = sorted({r["source"] for r in rows} | set(csv_param(sources) or []))
    fresh, warns = await freshness(request, srcs)
    summary = {"by_level": dict(Counter(r["level"] or "sin nivel" for r in rows)),
               "by_hazard": dict(Counter(r["hazard"] or "otros" for r in rows))}
    return envelope({"alerts": rows, "summary": summary}, sources=srcs, total_count=len(rows), freshness=fresh,
                    warnings=warns)

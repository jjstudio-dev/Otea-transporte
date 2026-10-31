"""Historial y gráficas (b)."""

from collections import defaultdict
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from dash_core.envelope import envelope
from dash_core.errors import ApiError
from dash_core.responses import ForecastEvolution, HistoryCompare, HistorySeries, HistoryVariables, Record, ok

from ._common import csv_param, get_location, iso_param

router = APIRouter(prefix="/history", tags=["history"])

# Variables diarias que se guardan ya agregadas (reanálisis); el resto se agrega desde horario
DAILY_VARS = {"temperature_2m_max", "temperature_2m_min", "temperature_2m_mean", "precipitation_sum",
              "wind_speed_10m_max", "wind_gusts_10m_max", "snowfall_sum", "shortwave_radiation_sum"}


async def _site(request: Request, location_id: str | None, site_key: str | None) -> str:
    if location_id:
        return (await get_location(request, location_id))["site_key"]
    if site_key:
        return site_key
    raise ApiError(400, "INVALID_PARAMETER", "Indica location_id o site_key")


@router.get("/variables", responses=ok(HistoryVariables))
async def variables(request: Request, location_id: str | None = None, site_key: str | None = None):
    site = await _site(request, location_id, site_key)
    store = request.app.state.store
    return envelope({"site_key": site, "observations": await store.available_variables(site),
                     "forecasts": await store.forecast_issues(site)})


@router.get("/series", responses=ok(HistorySeries))
async def series(request: Request, variable: str, location_id: str | None = None, site_key: str | None = None,
                 start: Annotated[str | None, Query(alias="from")] = None,
                 end: Annotated[str | None, Query(alias="to")] = None,
                 agg: Literal["raw", "hour", "day", "month", "year"] = "raw",
                 stat: Literal["avg", "min", "max", "sum", "count"] = "avg",
                 kind: str | None = None, source: str | None = None):
    site = await _site(request, location_id, site_key)
    rows = await request.app.state.store.series(site, variable, start=iso_param(start, "from"),
                                                end=iso_param(end, "to"), agg=agg, stat=stat, kind=kind,
                                                source=source)
    return envelope({"site_key": site, "variable": variable, "agg": agg, "stat": stat,
                     "points": [[r["t"], r["v"]] for r in rows]}, total_count=len(rows))


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


@router.get("/compare", responses=ok(HistoryCompare))
async def compare(request: Request, variable: str, years: str, location_id: str | None = None,
                  site_key: str | None = None, stat: Literal["avg", "min", "max", "sum"] = "avg",
                  normal: str = "1991-2020", window_days: Annotated[int, Query(ge=0, le=30)] = 7):
    """Años superpuestos por día del año + banda de la normal climatológica (p10, p50, p90)."""
    site = await _site(request, location_id, site_key)
    try:
        year_list = sorted({int(y) for y in csv_param(years) or []})
        n0, n1 = (int(x) for x in normal.split("-"))
    except ValueError:
        raise ApiError(400, "INVALID_PARAMETER", "years=2024,2025 y normal=1991-2020") from None
    if not year_list or len(year_list) > 12:
        raise ApiError(400, "INVALID_PARAMETER", "Entre 1 y 12 años")
    first, last = min(n0, *year_list), max(n1, *year_list)
    daily = variable in DAILY_VARS
    rows = await request.app.state.store.series(
        site, variable, start=f"{first}-01-01T00:00:00Z", end=f"{last}-12-31T23:59:59Z",
        agg="raw" if daily else "day", stat=stat)
    by_year: dict[int, dict[str, float]] = defaultdict(dict)
    for r in rows:
        if r["v"] is not None:
            by_year[int(r["t"][:4])][r["t"][5:10]] = r["v"]
    days = [f"{m:02d}-{d:02d}" for m in range(1, 13) for d in range(1, 32)
            if not (m in (4, 6, 9, 11) and d == 31) and not (m == 2 and d > 29)]
    index = {d: i for i, d in enumerate(days)}
    normal_band = []
    pools: list[list[float]] = [[] for _ in days]
    for y in range(n0, n1 + 1):
        for md, v in by_year.get(y, {}).items():
            if md in index:
                pools[index[md]].append(v)
    for i, md in enumerate(days):
        vals = []
        for k in range(-window_days, window_days + 1):
            vals.extend(pools[(i + k) % len(days)])
        vals.sort()
        normal_band.append([md, *(round(_percentile(vals, p), 2) if vals else None for p in (0.1, 0.5, 0.9))])
    return envelope({
        "site_key": site, "variable": variable, "stat": stat, "normal": f"{n0}-{n1}",
        "days": days,
        "years": {str(y): [[md, by_year.get(y, {}).get(md)] for md in days] for y in year_list},
        "normal_band": normal_band,
        "normal_years_with_data": sum(1 for y in range(n0, n1 + 1) if by_year.get(y)),
    })


@router.get("/forecast-evolution", responses=ok(ForecastEvolution))
async def forecast_evolution(request: Request, location_id: str, variable: str, valid_at: str,
                             resolution: Literal["hourly", "daily"] = "hourly", models: str | None = None):
    loc = await get_location(request, location_id)
    rows = await request.app.state.store.forecast_evolution(
        loc["site_key"], variable, iso_param(valid_at, "valid_at"), resolution=resolution, models=csv_param(models))
    out: dict[str, list] = defaultdict(list)
    for r in rows:
        out[r["model"]].append([r["issued_at"], r["value"]])
    return envelope({"variable": variable, "valid_at": iso_param(valid_at, "valid_at"), "models": out})


@router.get("/records", responses=ok(list[Record]))
async def records(request: Request, location_id: str):
    loc = await get_location(request, location_id)
    store = request.app.state.store
    spec = [("temperature_2m_max", True, "Máxima más alta"), ("temperature_2m_min", False, "Mínima más baja"),
            ("precipitation_sum", True, "Día más lluvioso"), ("wind_gusts_10m_max", True, "Racha más fuerte"),
            ("temperature_2m_min", True, "Mínima más alta (noche tropical)")]
    out = []
    for var, desc, label in spec:
        top = await store.top_values(loc["site_key"], var, descending=desc, limit=5)
        if top:
            out.append({"label": label, "variable": var, "top": top})
    return envelope(out)

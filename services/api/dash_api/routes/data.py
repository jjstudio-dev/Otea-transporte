import hashlib
import json
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response

from dash_core.envelope import envelope
from dash_core.errors import ApiError
from dash_core.responses import (
    EventCollection,
    EventNear,
    EventStat,
    ScalarPoint,
    SeriesInfo,
    TimelineBucket,
    TrackDetail,
    Tracks,
    WeatherCurrent,
    WeatherForecast,
    ok,
    raw,
)
from dash_core.timeutil import iso, utcnow

from ._common import bbox_param, csv_param, freshness, get_location, iso_param

# Un router por área: cada uno exige su scope de lectura (read:weather, read:events, read:history, read:tracks)
weather_router = APIRouter(tags=["weather"])
events_router = APIRouter(tags=["events"])
series_router = APIRouter(tags=["series"])
tracks_router = APIRouter(tags=["tracks"])

DEFAULT_HOURLY = ["temperature_2m", "precipitation", "wind_speed_10m", "wind_gusts_10m", "cloud_cover"]


# ------------------------------------------------------------------ tiempo
@weather_router.get("/weather/current", responses=ok(WeatherCurrent))
async def weather_current(request: Request, location_id: str):
    loc = await get_location(request, location_id)
    rows = await request.app.state.store.latest_observations(loc["site_key"], kind="model_current")
    values = {r["variable"]: {"value": r["value"], "observed_at": r["observed_at"], "source": r["source"]}
              for r in rows}
    sources = sorted({r["source"] for r in rows})
    fresh, warns = await freshness(request, sources, "current")
    return envelope({"location": loc, "values": values}, sources=sources, freshness=fresh, warnings=warns)


@weather_router.get("/weather/forecast", responses=ok(WeatherForecast))
async def weather_forecast(request: Request, location_id: str, variables: str | None = None,
                           resolution: Literal["hourly", "daily"] = "hourly", models: str | None = None,
                           hours: Annotated[int, Query(ge=1, le=384)] = 168):
    loc = await get_location(request, location_id)
    vars_ = csv_param(variables) or (DEFAULT_HOURLY if resolution == "hourly"
                                     else ["temperature_2m_max", "temperature_2m_min", "precipitation_sum"])
    now = utcnow()
    # Los valores diarios llevan valid_at a las 00:00 del día: se incluye el día en curso
    start = iso(now.replace(hour=0, minute=0, second=0, microsecond=0) if resolution == "daily"
                else now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1))
    end = iso(now + timedelta(hours=hours))
    data = await request.app.state.store.latest_forecast(loc["site_key"], vars_, resolution=resolution,
                                                         models=csv_param(models), start=start, end=end)
    fresh, warns = await freshness(request, ["open-meteo"] if data else [], "forecast")
    return envelope({"location": loc, "resolution": resolution, "variables": vars_, "models": data},
                    sources=sorted(data), freshness=fresh, warnings=warns)


SUMMARY_HOURLY = ["temperature_2m", "precipitation", "weather_code", "cloud_cover", "wind_speed_10m"]
SUMMARY_DAILY = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum", "wind_gusts_10m_max", "weather_code"]


@weather_router.get("/weather/summary", responses=ok(dict),
                    summary="Lo que pinta el Panel de una ubicación, en una llamada")
async def weather_summary(request: Request, location_id: str):
    """Actual, 7 días por horas y 11 por días de todos los modelos. Con ETag: si no ha cambiado, 304 sin cuerpo."""
    loc = await get_location(request, location_id)
    store = request.app.state.store
    now = utcnow()
    hour0 = now.replace(minute=0, second=0, microsecond=0)
    rows = await store.latest_observations(loc["site_key"], kind="model_current")
    current = {r["variable"]: {"value": r["value"], "observed_at": r["observed_at"], "source": r["source"]}
               for r in rows}
    hourly = await store.latest_forecast(loc["site_key"], SUMMARY_HOURLY, start=iso(hour0 - timedelta(hours=1)),
                                         end=iso(now + timedelta(hours=168)))
    daily = await store.latest_forecast(loc["site_key"], SUMMARY_DAILY, resolution="daily",
                                        start=iso(hour0.replace(hour=0)), end=iso(now + timedelta(hours=264)))
    data = {"location": loc, "current": current, "hourly": hourly, "daily": daily}
    tag = '"' + hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:20] + '"'
    headers = {"ETag": tag, "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    sources = sorted({r["source"] for r in rows} | ({"open-meteo"} if hourly or daily else set()))
    fresh, warns = await freshness(request, sources)
    body = envelope(data, sources=sources, freshness=fresh, warnings=warns)
    return JSONResponse(jsonable_encoder(body), headers=headers)


# ------------------------------------------------------------------ eventos
def _feature(e: dict) -> dict:
    geom = e.get("geometry") or ({"type": "Point", "coordinates": [e["lon"], e["lat"]]}
                                 if e.get("lat") is not None else None)
    props = {k: v for k, v in e.items() if k not in ("geometry", "lat", "lon")}
    return {"type": "Feature", "id": f"{e['source']}:{e['external_id']}", "geometry": geom, "properties": props}


@events_router.get("/events", responses=raw(EventCollection))
async def events(request: Request, types: str | None = None, bbox: str | None = None,
                 start: Annotated[str | None, Query(alias="from")] = None,
                 end: Annotated[str | None, Query(alias="to")] = None,
                 min_magnitude: float | None = None, sources: str | None = None,
                 limit: Annotated[int, Query(ge=1, le=10000)] = 2000):
    rows = await request.app.state.store.query_events(
        types=csv_param(types), bbox=bbox_param(bbox), start=iso_param(start, "from"), end=iso_param(end, "to"),
        min_magnitude=min_magnitude, sources=csv_param(sources), limit=limit)
    srcs = sorted({r["source"] for r in rows} | set(csv_param(sources) or []))
    fresh, warns = await freshness(request, srcs)
    return {"type": "FeatureCollection", "features": [_feature(r) for r in rows],
            "meta": envelope(None, sources=srcs, total_count=len(rows), freshness=fresh, warnings=warns)["meta"]}


@events_router.get("/events/near", responses=ok(list[EventNear]))
async def events_near(request: Request, location_id: str, radius_km: Annotated[float, Query(gt=0, le=5000)] = 300,
                      days: Annotated[int, Query(ge=1, le=36500)] = 7, types: str | None = None):
    loc = await get_location(request, location_id)
    rows = await request.app.state.store.query_events(
        types=csv_param(types), start=iso(utcnow() - timedelta(days=days)),
        near=(loc["lat"], loc["lon"], radius_km), limit=500)
    return envelope(rows, total_count=len(rows))


@events_router.get("/events/timeline", responses=ok(list[TimelineBucket]))
async def events_timeline(request: Request, bucket: Literal["hour", "day", "month", "year"] = "day",
                          types: str | None = None, bbox: str | None = None,
                          start: Annotated[str | None, Query(alias="from")] = None,
                          end: Annotated[str | None, Query(alias="to")] = None):
    rows = await request.app.state.store.events_timeline(
        bucket=bucket, types=csv_param(types), start=iso_param(start, "from"), end=iso_param(end, "to"),
        bbox=bbox_param(bbox))
    return envelope(rows)


@events_router.get("/events/stats", responses=ok(list[EventStat]))
async def events_stats(request: Request):
    return envelope(await request.app.state.store.event_stats())


# ------------------------------------------------------------------ series escalares
@series_router.get("/series", responses=ok(list[SeriesInfo]))
async def series_list(request: Request):
    return envelope(await request.app.state.store.list_series())


@series_router.get("/series/{series_key}", responses=ok(list[ScalarPoint]))
async def series_get(series_key: str, request: Request, region: str | None = None,
                     start: Annotated[str | None, Query(alias="from")] = None,
                     end: Annotated[str | None, Query(alias="to")] = None,
                     agg: Literal["raw", "hour", "day", "month"] = "raw",
                     stat: Literal["avg", "min", "max", "sum", "count"] = "avg"):
    rows = await request.app.state.store.scalar_series(series_key, region=region, start=iso_param(start, "from"),
                                                        end=iso_param(end, "to"), agg=agg, stat=stat)
    srcs = sorted({r["source"] for r in rows if r.get("source")})
    fresh, warns = await freshness(request, srcs)
    return envelope(rows, total_count=len(rows), sources=srcs, freshness=fresh, warnings=warns)


# ------------------------------------------------------------------ seguimiento
@tracks_router.get("/tracks", responses=ok(Tracks))
async def tracks(request: Request, type: Literal["aircraft", "vessel"] = "aircraft", bbox: str | None = None,
                 military: bool | None = None):
    live = request.app.state.cache.get(f"tracks:{type}") or {"items": [], "updated_at": None, "sources": []}
    items = live["items"]
    box = bbox_param(bbox)
    if box:
        w, s, e, n = box
        items = [i for i in items if s <= i["lat"] <= n and w <= i["lon"] <= e]
    if military is not None:
        items = [i for i in items if bool(i.get("military")) == military]
    fresh, warns = await freshness(request, live.get("sources", []))
    return envelope({"type": type, "updated_at": live["updated_at"], "items": items},
                    sources=live.get("sources", []), total_count=len(items), freshness=fresh, warnings=warns)


@tracks_router.get("/tracks/{type}/{object_id}", responses=ok(TrackDetail))
async def track_detail(type: str, object_id: str, request: Request,
                       hours: Annotated[int, Query(ge=1, le=24 * 365)] = 6):
    store = request.app.state.store
    meta = await store.get_track(type, object_id)
    trail = await store.trail(type, object_id, start=iso(utcnow() - timedelta(hours=hours)))
    if meta is None and not trail:
        raise ApiError(404, "NOT_FOUND", f"Sin datos de {type} {object_id}")
    return envelope({"track": meta, "trail": trail})

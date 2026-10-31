"""API para tus apps: addon de servicio que solo lee el almacén.

Rutas en /v1/x/app-api (cada router exige su scope):
  GET /catalog                     read:weather   ubicaciones, variables, series, eventos, fuentes y licencias
  GET /summary?location_id         read:weather   respuesta compacta para el móvil
  GET /history?location_id&variables=a,b&from&to&agg&stat&cursor   read:history   historial por bloques
  GET /sync?datasets=events,series,observations,alerts&cursor      read:*         cambios incrementales
  GET /export?dataset&format=csv|json|geojson&from&to              export         descarga en streaming
  WS  /stream?topics=events,alerts,tracks,series,ingest,connectivity  stream    push en vivo desde el bus

Versionado propio (app_api 1.x): un cambio incompatible para las apps va en /v1/x/app-api/v2/... y se
mantiene la versión anterior. Filtro de licencias: activo solo para keys con el scope `client:shared`.
"""

import asyncio
import contextlib
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from dash_core.sdk import (
    ApiError,
    CoreContext,
    LicenseNotice,
    Plugin,
    decode_cursor,
    encode_cursor,
    envelope,
    freshness_warnings,
    iso,
    norm_iso,
    utcnow,
)

from .formats import MEDIA, as_csv, as_geojson, as_ndjson

API_VERSION = "1.0"
HOURLY = ["temperature_2m", "precipitation", "wind_speed_10m", "wind_gusts_10m", "cloud_cover", "weather_code"]
DAILY = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum", "wind_gusts_10m_max", "weather_code"]
AIR = ["european_aqi", "pm2_5", "pm10", "uv_index"]
PREFERRED_MODELS = ("ecmwf_ifs025", "best_match", "icon_eu", "gfs_seamless")
DATASETS = ("events", "observations", "series", "alerts")
STREAM_TOPICS = {"events": "events.*", "alerts": "alerts.*", "tracks": "tracks.updated", "series": "series.*",
                 "ingest": "ingest.finished", "connectivity": "connectivity.changed"}
STREAM_QUEUE = 500
STREAM_PING_S = 25
NO_REDISTRIBUTION = "no-redistribution"


def _iso_param(value: str | None, name: str) -> str | None:
    if not value:
        return None
    try:
        return norm_iso(value)
    except ValueError:
        raise ApiError(400, "INVALID_PARAMETER", f"Fecha inválida en {name}: {value!r}") from None


def _csv(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


class AppApiPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        weather, history, sync = APIRouter(), APIRouter(), APIRouter()
        export, stream = APIRouter(), APIRouter()
        weather.add_api_route("/catalog", self.catalog, methods=["GET"], summary="Catálogo de datos disponibles")
        weather.add_api_route("/summary", self.summary, methods=["GET"], summary="Resumen compacto de una ubicación")
        history.add_api_route("/history", self.history, methods=["GET"], summary="Historial multivariable")
        sync.add_api_route("/sync", self.sync, methods=["GET"], summary="Cambios incrementales por cursor")
        export.add_api_route("/export", self.export, methods=["GET"], summary="Exportación en streaming")
        stream.add_api_websocket_route("/stream", self.stream)
        ctx.add_router(weather, scope="read:weather")
        ctx.add_router(history, scope="read:history")
        ctx.add_router(sync, scope="read:*")
        ctx.add_router(export, scope="export")
        ctx.add_router(stream, scope="stream")

    # ------------------------------------------------------------------ utilidades
    @property
    def store(self):
        return self.ctx.store

    async def _location(self, location_id: str) -> dict:
        loc = await self.store.get_location(location_id)
        if loc is None:
            raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
        return loc

    def _directory(self) -> dict[str, dict]:
        entries = self.ctx.directory() if self.ctx.directory else []
        return {e["id"]: e for e in entries}

    @staticmethod
    def _plugin_id(source: str) -> str:
        return source.replace(".", "-")

    def _notices(self, sources: set[str]) -> list[LicenseNotice]:
        directory = self._directory()
        out = []
        for source in sorted(sources):
            entry = directory.get(self._plugin_id(source)) or directory.get(source)
            if entry and entry.get("attribution"):
                out.append(LicenseNotice(source=source, license=", ".join(entry["license_policies"]) or "ver fuente",
                                         text=entry["attribution"]))
        return out

    def _blocked(self, request: Request) -> set[str]:
        """Fuentes que no se pueden redistribuir: solo se filtran para clientes compartidos."""
        principal = getattr(request.state, "principal", None)
        if principal is None or "client:shared" not in principal.scopes:
            return set()
        return {pid for pid, e in self._directory().items() if NO_REDISTRIBUTION in e.get("license_policies", [])}

    def _allowed(self, blocked: set[str], source: str | None) -> bool:
        return not source or self._plugin_id(source) not in blocked

    async def _envelope(self, data, sources: set[str], **meta):
        fresh = await self.ctx.freshness(sorted(sources)) if sources else {}
        return envelope(data, sources=sorted(sources), freshness=fresh, license_notices=self._notices(sources),
                        warnings=freshness_warnings(fresh), app_api_version=API_VERSION, **meta)

    # ------------------------------------------------------------------ 
    async def catalog(self, request: Request):
        blocked = self._blocked(request)
        store = self.store
        locs = await store.list_locations()
        # Consultas independientes a la vez: con PostgreSQL van en paralelo por el pool (con SQLite, en serie)
        per_loc = [q for loc in locs for q in (store.available_variables(loc["site_key"]),
                                               store.forecast_issues(loc["site_key"]))]
        *found, all_series, all_events, all_summary = await asyncio.gather(
            *per_loc, store.list_series(), store.event_stats(), store.source_summary())
        locations = [{**loc, "variables": [v for v in found[2 * i] if self._allowed(blocked, v["source"])],
                      "forecasts": found[2 * i + 1]} for i, loc in enumerate(locs)]
        series = [s for s in all_series if self._allowed(blocked, s["source"])]
        events = [e for e in all_events if self._allowed(blocked, e["source"])]
        summary = [r for r in all_summary if self._allowed(blocked, r["source"])]
        sources = {r["source"] for r in summary}
        plugins = [{k: e[k] for k in ("id", "name", "category", "status", "attribution", "offline")}
                   for e in self._directory().values() if e["id"] not in blocked]
        return await self._envelope({"locations": locations, "series": series, "event_types": events,
                                     "sources": summary, "plugins": plugins,
                                     "datasets": {"sync": list(DATASETS), "export": ["observations", "events",
                                                                                     "series"],
                                                  "stream": sorted(STREAM_TOPICS)}}, sources)

    # ------------------------------------------------------------------ 
    async def summary(self, request: Request, location_id: str, model: str | None = None,
                      radius_km: Annotated[float | None, Query(gt=0, le=3000)] = None):
        loc = await self._location(location_id)
        site, now = loc["site_key"], utcnow()
        sources: set[str] = set()
        current = {}
        for r in await self.store.latest_observations(site, kind="model_current"):
            current[r["variable"]] = r["value"]
            current.setdefault("observed_at", r["observed_at"])
            sources.add(r["source"])

        issues = {i["model"] for i in await self.store.forecast_issues(site) if i["resolution"] == "hourly"}
        chosen = model or next((m for m in PREFERRED_MODELS if m in issues), next(iter(sorted(issues)), None))
        start_h = iso(now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1))
        hourly = await self.store.latest_forecast(site, HOURLY, resolution="hourly",
                                                  models=[chosen] if chosen else None, start=start_h,
                                                  end=iso(now + timedelta(hours=48)))
        daily = await self.store.latest_forecast(site, DAILY, resolution="daily",
                                                 start=iso(now.replace(hour=0, minute=0, second=0, microsecond=0)),
                                                 end=iso(now + timedelta(days=7)))
        air = await self.store.latest_forecast(site, AIR, resolution="hourly", models=["cams"], start=start_h,
                                               end=iso(now + timedelta(hours=24)))
        if hourly or daily:
            sources.add("open-meteo")
        near = await self.store.query_events(near=(loc["lat"], loc["lon"], radius_km or loc["watch_radius_km"]),
                                             start=iso(now - timedelta(days=3)), limit=20)
        sources |= {e["source"] for e in near}
        kp = await self.store.scalar_series("swpc.kp", start=iso(now - timedelta(days=1)))
        if kp:
            sources.add("swpc")
        blocked = self._blocked(request)
        near = [e for e in near if self._allowed(blocked, e["source"])]
        data = {
            "location": {k: loc[k] for k in ("id", "name", "lat", "lon", "timezone", "site_key")},
            "now": current,
            "hourly": {"model": chosen, **(hourly.get(chosen) or {"issued_at": None, "series": {}})},
            "daily": {m: v for m, v in daily.items()},
            "air": (air.get("cams") or {}).get("series", {}),
            "events": [{k: e.get(k) for k in ("source", "external_id", "type", "title", "magnitude", "started_at",
                                                 "lat", "lon", "distance_km")} for e in near],
            "kp": kp[-1] if kp else None,
        }
        return await self._envelope(data, {s for s in sources if self._allowed(blocked, s)})

    # ------------------------------------------------------------------ 
    async def history(self, location_id: str, variables: str,
                      start: Annotated[str | None, Query(alias="from")] = None,
                      end: Annotated[str | None, Query(alias="to")] = None,
                      agg: Literal["raw", "hour", "day", "month", "year"] = "raw",
                      stat: Literal["avg", "min", "max", "sum", "count"] = "avg",
                      limit: Annotated[int, Query(ge=10, le=50000)] = 5000, cursor: str | None = None):
        """Varias variables en una llamada, por bloques de `limit` puntos y con cursor para el siguiente bloque."""
        loc = await self._location(location_id)
        names = _csv(variables)
        if not names or len(names) > 20:
            raise ApiError(400, "INVALID_PARAMETER", "Entre 1 y 20 variables separadas por comas")
        state = decode_cursor(cursor)
        frm = state.get("from") or _iso_param(start, "from")
        to = _iso_param(end, "to")
        fetched = {v: await self.store.series(loc["site_key"], v, start=frm, end=to, agg=agg, stat=stat,
                                              limit=limit + 1) for v in names}
        overflow = [rows[limit]["t"] for rows in fetched.values() if len(rows) > limit]
        cutoff = min(overflow) if overflow else None
        out = {v: [[r["t"], r["v"]] for r in rows if cutoff is None or r["t"] < cutoff] for v, rows in fetched.items()}
        next_cursor = encode_cursor({"from": cutoff, "to": to, "vars": names}) if cutoff else None
        return await self._envelope({"location_id": location_id, "agg": agg, "stat": stat, "series": out,
                                     "cursor": next_cursor, "has_more": cutoff is not None}, set(),
                                    total_count=sum(len(p) for p in out.values()))

    # ------------------------------------------------------------------ 
    async def sync(self, request: Request, datasets: str = "events,series", location_id: str | None = None,
                   cursor: str | None = None, limit: Annotated[int, Query(ge=1, le=5000)] = 1000):
        """Primera llamada sin cursor = todo desde el principio; después, solo lo nuevo o cambiado."""
        wanted = _csv(datasets)
        unknown = set(wanted) - set(DATASETS)
        if unknown or not wanted:
            raise ApiError(400, "INVALID_PARAMETER", f"datasets válidos: {', '.join(DATASETS)}")
        state = decode_cursor(cursor)
        site = None
        if "observations" in wanted:
            if not location_id:
                raise ApiError(400, "INVALID_PARAMETER", "observations exige location_id")
            site = (await self._location(location_id))["site_key"]
            if state.get("site") not in (None, site):
                raise ApiError(400, "INVALID_PARAMETER", "El cursor es de otra ubicación")
        blocked = self._blocked(request)
        data, more_any, sources = {}, False, set()
        new_state = dict(state)
        for ds in wanted:
            rows, after, more = await self.store.changes(ds, after=state.get(ds), limit=limit,
                                                         key=site if ds == "observations" else None)
            rows = [r for r in rows if self._allowed(blocked, r.get("source"))]
            sources |= {r["source"] for r in rows if r.get("source")}
            data[ds] = rows
            new_state[ds] = after
            more_any |= more
        if site:
            new_state["site"] = site
        data["cursor"] = encode_cursor(new_state)
        data["has_more"] = more_any
        return await self._envelope(data, sources, total_count=sum(len(data[d]) for d in wanted))

    # ------------------------------------------------------------------ 
    async def export(self, request: Request, dataset: Literal["observations", "events", "series"],
                     format: Literal["csv", "json", "geojson"] = "csv",
                     start: Annotated[str | None, Query(alias="from")] = None,
                     end: Annotated[str | None, Query(alias="to")] = None,
                     location_id: str | None = None, variables: str | None = None, series_key: str | None = None,
                     types: str | None = None):
        frm, to = _iso_param(start, "from"), _iso_param(end, "to")
        blocked = self._blocked(request)
        if format == "geojson" and dataset != "events":
            raise ApiError(400, "INVALID_PARAMETER", "geojson solo para dataset=events")
        if dataset == "observations":
            if not location_id:
                raise ApiError(400, "INVALID_PARAMETER", "observations exige location_id")
            site = (await self._location(location_id))["site_key"]
            names = _csv(variables) or sorted({v["variable"] for v in await self.store.available_variables(site)
                                               if self._allowed(blocked, v["source"])})
            columns = ["variable", "t", "v"]

            async def rows():
                for name in names:
                    for r in await self.store.series(site, name, start=frm, end=to):
                        yield {"variable": name, "t": r["t"], "v": r["v"]}
            filename = f"observaciones_{location_id}"
        elif dataset == "series":
            if not series_key:
                raise ApiError(400, "INVALID_PARAMETER", "series exige series_key")
            columns = ["series_key", "region", "kind", "t", "v", "source"]

            async def rows():
                for r in await self.store.scalar_series(series_key, start=frm, end=to):
                    if self._allowed(blocked, r.get("source")):
                        yield {"series_key": series_key, **r}
            filename = f"serie_{series_key}"
        else:
            columns = ["source", "external_id", "type", "started_at", "lat", "lon", "magnitude", "magnitude_unit",
                       "depth_km", "title", "url"]

            async def rows():
                for e in await self.store.query_events(types=_csv(types) or None, start=frm, end=to, limit=100_000):
                    if self._allowed(blocked, e["source"]):
                        yield e
            filename = "eventos"
        if format == "csv":
            body = as_csv(columns, rows())
        elif format == "geojson":
            body = as_geojson(rows(), [n.text for n in self._notices(set(self._directory()))])
        else:
            body = as_ndjson(rows())
        ext = {"csv": "csv", "json": "ndjson", "geojson": "geojson"}[format]
        return StreamingResponse(body, media_type=MEDIA[format],
                                 headers={"Content-Disposition": f'attachment; filename="{filename}.{ext}"'})

    # ------------------------------------------------------------------ 
    async def stream(self, websocket: WebSocket, topics: str = "events,tracks,ingest"):
        wanted = _csv(topics) or ["events"]
        unknown = set(wanted) - set(STREAM_TOPICS)
        subprotocol = "dt.v1" if "dt.v1" in websocket.headers.get("sec-websocket-protocol", "") else None
        await websocket.accept(subprotocol=subprotocol)
        if unknown:
            await websocket.send_json({"type": "error", "code": "INVALID_PARAMETER",
                                       "message": f"temas válidos: {', '.join(sorted(STREAM_TOPICS))}"})
            await websocket.close(code=1003)
            return
        queue: asyncio.Queue = asyncio.Queue(maxsize=STREAM_QUEUE)
        handlers = []
        for name in wanted:
            async def handler(payload, _name=name):
                if queue.full():  # cliente lento: se descarta lo más antiguo
                    queue.get_nowait()
                queue.put_nowait({"type": "event", "topic": _name, "data": payload})
            self.ctx.bus.subscribe(STREAM_TOPICS[name], handler)
            handlers.append((STREAM_TOPICS[name], handler))
        await websocket.send_json({"type": "hello", "topics": wanted, "app_api_version": API_VERSION})

        async def reader():  # detecta la desconexión del cliente
            while True:
                await websocket.receive_text()

        reading = asyncio.create_task(reader())
        try:
            while True:
                getter = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait({getter, reading}, timeout=STREAM_PING_S,
                                             return_when=asyncio.FIRST_COMPLETED)
                if reading in done:
                    getter.cancel()
                    break
                if getter in done:
                    msg = getter.result()
                else:
                    getter.cancel()
                    msg = {"type": "ping", "at": iso(utcnow())}
                await websocket.send_json(msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            reading.cancel()
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                await reading
            for pattern, handler in handlers:
                self.ctx.bus.unsubscribe(pattern, handler)


def create_plugin() -> Plugin:
    return AppApiPlugin()

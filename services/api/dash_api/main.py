import hashlib
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from dash_core import logsetup
from dash_core.bus import RedisStreamsBus, make_bus
from dash_core.cache import TTLCache
from dash_core.config import Settings, get_settings
from dash_core.connectivity import ConnectivityMonitor
from dash_core.coretasks import core_tasks as make_core_tasks
from dash_core.envelope import CONNECTIVITY
from dash_core.errors import ApiError
from dash_core.plugins import PluginRegistry
from dash_core.scheduler import InProcessScheduler
from dash_core.store import create_store

from .security import ensure_initial_password

log = logging.getLogger("dash_api")


def _error_body(request: Request, code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {},
                      "trace_id": getattr(request.state, "trace_id", None)}}


DEFAULT_PLUGIN_SCOPE = "read:plugins"
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                    "X-Frame-Options": "DENY", "Cross-Origin-Resource-Policy": "same-origin"}


async def with_etag(request: Request, response):
    """ ETag débil sobre el JSON (sin generated_at) y 304 si el cliente ya lo tiene."""
    body = b"".join([chunk async for chunk in response.body_iterator])
    stable = re.sub(rb'"generated_at":"[^"]*"', b"", body)
    etag = 'W/"' + hashlib.sha1(stable, usedforsecurity=False).hexdigest()[:20] + '"'
    headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
    headers["ETag"] = etag
    headers.setdefault("Cache-Control", "private, no-cache")
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers={k: v for k, v in headers.items()
                                                  if k.lower() not in ("content-type",)})
    return Response(content=body, status_code=response.status_code, headers=headers,
                    media_type=response.media_type)


def create_app(settings: Settings | None = None, registry: PluginRegistry | None = None, *, store=None) -> FastAPI:
    settings = settings or get_settings()
    settings.check_security()  # no arranca fuera de loopback sin autenticación
    store = store or (registry.store if registry and registry.store else create_store(settings))
    bus = registry.bus if registry and registry.bus else make_bus(settings, origin="api")
    cache = registry.cache if registry and registry.cache else TTLCache()
    if registry is None:
        registry = PluginRegistry(settings, store=store, bus=bus, cache=cache).discover()
    registry.attach(store, bus, cache)

    # sin sondas (tests) o en modo replay no hay monitor y el estado es siempre "online"
    monitor = ConnectivityMonitor(
        [] if settings.http_replay else settings.connectivity_probes, interval_s=settings.connectivity_interval_s,
        user_agent=settings.user_agent,
        on_change=lambda old, new: bus.publish("connectivity.changed", {"from": old, "to": new}))

    def skip_task(task) -> str | None:
        return "offline" if monitor.state == "offline" and task.network == "internet" else None

    core_tasks = make_core_tasks(settings, store, bus, registry)  # E7: copias, retención y vigilante de disco

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.started_at = time.monotonic()
        await ensure_initial_password(store, settings.password)
        await registry.startup()
        if isinstance(bus, RedisStreamsBus):  # API y worker separados: lo que publica el worker llega aquí
            bus.start_reader()
        if monitor.enabled:
            await monitor.check()  # estado real antes de lanzar las tareas de arranque
            monitor.start()
        scheduler = None
        if settings.scheduler == "inprocess":
            scheduler = InProcessScheduler([*registry.tasks(), *core_tasks], skip=skip_task)
            scheduler.start()
        app.state.scheduler = scheduler
        yield
        if scheduler:
            await scheduler.stop()
        await monitor.stop()
        if isinstance(bus, RedisStreamsBus):
            await bus.stop_reader()
        await bus.drain()
        await registry.shutdown()

    app = FastAPI(title="Otea API", version=settings.version, lifespan=lifespan,
                  docs_url="/docs" if settings.env == "dev" else None)
    app.state.settings = settings
    app.state.registry = registry
    app.state.store = store
    app.state.bus = bus
    app.state.cache = cache
    app.state.scheduler = None
    app.state.connectivity = monitor
    app.state.core_tasks = core_tasks
    app.state.freshness_policy = registry.freshness_policy()

    @app.middleware("http")
    async def trace_id(request: Request, call_next):
        request.state.trace_id = request.headers.get("x-trace-id") or uuid.uuid4().hex
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > settings.max_body_bytes:  # hardening (E7)
            return JSONResponse(_error_body(request, "PAYLOAD_TOO_LARGE",
                                            f"Petición mayor de {settings.max_body_bytes} bytes"), status_code=413)
        token = CONNECTIVITY.set(monitor.state)
        try:
            response = await call_next(request)
        finally:
            CONNECTIVITY.reset(token)
        response.headers["X-Trace-Id"] = request.state.trace_id
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        is_json = response.headers.get("content-type", "").startswith("application/json")
        if request.method == "GET" and response.status_code == 200 and is_json:
            response = await with_etag(request, response)
        return response

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                           allow_methods=["GET", "POST", "DELETE"],
                           allow_headers=["Authorization", "X-API-Key", "Content-Type", "X-Trace-Id"],
                           expose_headers=["X-Trace-Id", "Retry-After", "ETag"])

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return JSONResponse(_error_body(request, exc.code, exc.message, exc.details), status_code=exc.status,
                            headers=exc.headers or None)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        details = {"errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}
        return JSONResponse(_error_body(request, "INVALID_PARAMETER", "Parámetros inválidos", details), 400)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("error no controlado")
        return JSONResponse(_error_body(request, "INTERNAL", "Error interno"), status_code=500)

    from dash_core.responses import ERRORS

    from .routes import alerts, auth, core, data, digest, history, ingest, layers, locations, nearby, prefs
    from .security import require

    # (router, scope de lectura). Escrituras: admin. None = público.
    routers = [
        (core.public_router, None), (auth.router, None),
        (ingest.router, None),  # autoriza dentro: el scope depende del esquema (ingest:<schema>)
        (core.router, "read:status"), (core.admin_router, "admin"),
        (locations.router, "read:weather"), (prefs.router, "read:weather"), (data.weather_router, "read:weather"),
        (data.events_router, "read:events"), (alerts.router, "read:alerts"), (nearby.router, "read:alerts"),
        (digest.router, "read:alerts"),
        (data.series_router, "read:history"),
        (data.tracks_router, "read:tracks"), (history.router, "read:history"), (layers.router, "read:layers"),
    ]
    for router, scope in routers:
        deps = [require(scope)] if scope else []
        app.include_router(router, prefix="/v1", dependencies=deps, responses=ERRORS)
    for p in registry.active():
        default_scope = p.manifest.provides.route_scope or DEFAULT_PLUGIN_SCOPE
        for router in p.ctx.routers:
            scope = p.ctx.router_scopes.get(id(router), default_scope)
            app.include_router(router, prefix=f"/v1/x/{p.id}", tags=[f"plugin:{p.id}"],
                               dependencies=[require(scope)], responses=ERRORS)

    return app


def app_factory() -> FastAPI:
    """Entrada de uvicorn: `uvicorn dash_api.main:app_factory --factory`."""
    settings = get_settings()
    logsetup.configure(settings.log_format, settings.log_file, settings.log_level)
    return create_app(settings)

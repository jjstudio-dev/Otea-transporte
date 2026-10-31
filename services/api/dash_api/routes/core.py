from collections import Counter
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from dash_core import keys as keys_mod
from dash_core import retention, tilecache
from dash_core.auth import hash_token, new_token, valid_scope
from dash_core.backup import list_backups
from dash_core.coretasks import tiles_dir
from dash_core.disk import disk_state
from dash_core.envelope import envelope
from dash_core.errors import ApiError
from dash_core.plugins import settings as plugin_settings
from dash_core.responses import (
    ApiKey,
    ApiKeyCreated,
    Envelope,
    Health,
    KeyStatus,
    PluginInfo,
    Ready,
    Retention,
    Revoked,
    Sources,
    TaskTriggered,
    ok,
)
from dash_core.timeutil import iso

public_router = APIRouter(tags=["core"])   # sin autenticación
router = APIRouter(tags=["core"])          # read:status
admin_router = APIRouter(prefix="/admin", tags=["admin"])  # admin


WEB_TYPES = {".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
             ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
             ".png": "image/png", ".webp": "image/webp", ".woff2": "font/woff2"}


@public_router.get("/plugins/{plugin_id}/web/{path:path}", include_in_schema=False)
async def plugin_web(plugin_id: str, path: str, request: Request):
    """Ficheros web de un plugin activo. Solo dentro de su web/ y con extensiones de la lista blanca."""
    p = request.app.state.registry.plugins.get(plugin_id)
    base = p.web_dir if p and p.active else None
    if base is None:
        raise ApiError(404, "NOT_FOUND", f"El plugin {plugin_id} no tiene parte web activa")
    target = (base / path).resolve()
    ctype = WEB_TYPES.get(target.suffix.lower())
    if ctype is None or not target.is_relative_to(base.resolve()) or not target.is_file():
        raise ApiError(404, "NOT_FOUND", "Fichero web desconocido")
    return Response(target.read_bytes(), media_type=ctype, headers={"Cache-Control": "no-cache"})


@public_router.get("/health", responses=ok(Health))
async def health(request: Request):
    """Liveness: el proceso responde. No toca dependencias."""
    return envelope({"status": "ok", "version": request.app.state.settings.version})


def _disk(settings) -> dict:
    """Estado del disco de datos con los umbrales de retention.yaml: ok, warn, act o critical."""
    try:
        cfg = retention.load(settings)
    except ValueError:  # retention.yaml inválido: lo informa /v1/retention; aquí, umbrales por defecto
        cfg = retention.defaults(settings)
    return disk_state(settings.data_dir, warn_used=cfg.disk_warn_used, act_used=cfg.disk_act_used)


@router.get("/ready", responses={**ok(Ready), 503: {"model": Envelope[Ready], "description": "No preparado"}})
async def ready(request: Request):
    """Readiness: almacén y disco. Los plugins con error y la falta de red no bloquean (degradación controlada)."""
    state = request.app.state
    try:
        store = await state.store.ping()
    except Exception as exc:  # noqa: BLE001
        store = {"ok": False, "error": type(exc).__name__}
    plugins = list(state.registry.plugins.values())
    scheduler = state.scheduler
    backups = list_backups(state.settings.data_dir, state.store.backend)
    disk = _disk(state.settings)
    ok = store["ok"] and disk["ok"]
    body = envelope({
        "ready": ok,
        "checks": {
            "store": store, "disk": disk,
            "scheduler": "inprocess" if scheduler else state.settings.scheduler,
            "connectivity": state.connectivity.snapshot(),
            "plugins": dict(Counter(p.status for p in plugins)),
            "last_backup": backups[-1].name if backups else None,
        },
        "plugins": {p.id: p.status for p in plugins},
    })
    return body if ok else JSONResponse(body, status_code=503)


@router.get("/plugins", responses=ok(list[PluginInfo]))
async def plugins(request: Request):
    registry = request.app.state.registry
    wanted_off = plugin_settings.desired_disabled(request.app.state.settings.data_dir)
    env_off = set(request.app.state.settings.disabled_plugins)
    items = []
    for p in sorted(registry.plugins.values(), key=lambda x: x.id):
        s = p.summary()
        # lo que quiere el dueño (Ajustes → Addons) frente a cómo arrancó; distinto = reiniciar
        s["enabled_desired"] = p.id not in wanted_off and p.id not in env_off
        s["disabled_by_env"] = p.id in env_off
        s["restart_pending"] = s["enabled_desired"] != (p.status != "disabled")
        items.append(s)
    return envelope(items, total_count=len(items))


@router.get("/sources", responses=ok(Sources))
async def sources(request: Request):
    """Estado de cada fuente: ejecuciones, último resultado y última ejecución de sus tareas."""
    store = request.app.state.store
    scheduler = request.app.state.scheduler
    return envelope({
        "summary": await store.source_summary(),
        "recent_runs": await store.recent_runs(limit=60),
        "tasks": [{"name": t.name, "schedule": t.schedule, "run_on_start": t.run_on_start,
                   "last": scheduler.last_runs.get(t.name) if scheduler else None}
                  for t in [*request.app.state.registry.tasks(), *request.app.state.core_tasks]],
        "store": await store.stats(),
    })


@router.get("/retention", responses=ok(Retention))
async def retention_status(request: Request):
    """Reglas de retención en vigor (retention.yaml o por defecto), cortes, disco y caché de teselas."""
    settings = request.app.state.settings
    try:
        cfg = retention.load(settings)
    except ValueError as exc:
        raise ApiError(500, "INVALID_CONFIG", f"retention.yaml inválido: {exc}") from exc
    return envelope({
        **cfg.as_dict(),
        "cutoffs": retention.cutoffs(cfg),
        "cutoffs_if_disk_full": retention.cutoffs(cfg, emergency=True),
        "disk": disk_state(settings.data_dir, warn_used=cfg.disk_warn_used, act_used=cfg.disk_act_used),
        "tiles_bytes": tilecache.cache_size(tiles_dir(settings)),
        "note": "Las purgas no se propagan por el cursor de /sync (changes): solo se borran filas antiguas.",
    })


@router.get("/keys", responses=ok(list[KeyStatus]))
async def keys(request: Request):
    """Keys que piden los plugins: si están, cuándo caducan y dónde renovarlas. Nunca devuelve una key."""
    state = request.app.state
    report = await keys_mod.keys_report(state.registry, state.registry.secrets, state.store)
    return envelope(report, total_count=len(report))


class KeyExpiryIn(BaseModel):
    expires_at: str | None = Field(None, description="Fecha ISO (AAAA-MM-DD) o null para volver a la automática")


@admin_router.put("/keys/{name}/expiry", responses=ok(list[KeyStatus]))
async def set_key_expiry(name: str, body: KeyExpiryIn, request: Request):
    """Fija a mano la caducidad de una key que no la lleva dentro (se olvida al cambiar la key)."""
    state = request.app.state
    if name not in keys_mod.required_keys(state.registry):
        raise ApiError(404, "NOT_FOUND", f"Ningún plugin pide la key {name}")
    expires = None
    if body.expires_at:
        try:
            expires = iso(datetime.fromisoformat(body.expires_at[:10]).replace(tzinfo=UTC, hour=23, minute=59))
        except ValueError:
            raise ApiError(400, "INVALID_PARAMETER", "expires_at debe ser AAAA-MM-DD") from None
    try:
        await keys_mod.set_manual_expiry(state.store, state.registry.secrets, name, expires)
    except LookupError:
        raise ApiError(409, "NO_KEY", f"Aún no has guardado la key {name}") from None
    await keys_mod.KeysWatch(state.registry, state.store)()        # avisos al día al momento
    report = await keys_mod.keys_report(state.registry, state.registry.secrets, state.store)
    return envelope(report, total_count=len(report))


@admin_router.post("/tasks/{name}/run", responses=ok(TaskTriggered))
async def run_task(name: str, request: Request):
    """Lanza ya una tarea programada (útil para probar una fuente)."""
    scheduler = request.app.state.scheduler
    if scheduler is None:
        raise ApiError(409, "SCHEDULER_OFF", "El planificador en proceso no está activo")
    try:
        started = scheduler.trigger(name)
    except KeyError:
        raise ApiError(404, "NOT_FOUND", f"Tarea desconocida: {name}") from None
    return envelope({"task": name, "started": started, "already_running": not started})


# ------------------------------------------------------------------ API keys
class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(min_length=1)
    rate_per_min: int | None = Field(None, ge=0, le=100000)


@admin_router.get("/apikeys", responses=ok(list[ApiKey]))
async def list_keys(request: Request):
    keys = await request.app.state.store.list_api_keys()
    return envelope(keys, total_count=len(keys))


@admin_router.post("/apikeys", status_code=201, responses=ok(ApiKeyCreated, 201))
async def create_key(body: ApiKeyIn, request: Request):
    """El token se devuelve solo en esta respuesta; después solo queda su hash."""
    bad = [s for s in body.scopes if not valid_scope(s)]
    if bad:
        raise ApiError(400, "INVALID_PARAMETER", f"Scopes desconocidos: {bad}", {"scopes": bad})
    token = new_token()
    key = await request.app.state.store.add_api_key(name=body.name, token_hash=hash_token(token),
                                                    scopes=body.scopes, rate_per_min=body.rate_per_min)
    return envelope({**key, "token": token}, warnings=["Guarda el token ahora: no se volverá a mostrar"])


@admin_router.delete("/apikeys/{key_id}", responses=ok(Revoked))
async def revoke_key(key_id: str, request: Request):
    if not await request.app.state.store.revoke_api_key(key_id):
        raise ApiError(404, "NOT_FOUND", f"Key desconocida o ya revocada: {key_id}")
    return envelope({"revoked": key_id})


# ---------------------------------------------------------------- ajustes y activación de plugins
def _plugin(request: Request, plugin_id: str):
    p = request.app.state.registry.plugins.get(plugin_id)
    if p is None or p.manifest is None:
        raise ApiError(404, "NOT_FOUND", f"Plugin desconocido: {plugin_id}")
    return p


@admin_router.get("/plugins/{plugin_id}/settings", responses=ok(dict))
async def plugin_settings_read(plugin_id: str, request: Request):
    """Esquema de los ajustes del plugin, sus valores efectivos y lo guardado."""
    p = _plugin(request, plugin_id)
    saved = await request.app.state.store.kv_get(plugin_settings.kv_key(plugin_id)) or {}
    schema = {k: s.model_dump(exclude_none=True) for k, s in p.manifest.settings.items()}
    return envelope({"id": plugin_id, "schema": schema,
                     "values": plugin_settings.merged(p.manifest.settings, saved), "saved": saved})


@admin_router.put("/plugins/{plugin_id}/settings", responses=ok(dict))
async def plugin_settings_write(plugin_id: str, body: dict, request: Request):
    """Guarda los ajustes enviados (un valor null vuelve al de por defecto). Valen sin reiniciar."""
    p = _plugin(request, plugin_id)
    store = request.app.state.store
    saved = await store.kv_get(plugin_settings.kv_key(plugin_id)) or {}
    clean = plugin_settings.validate(p.manifest.settings, body)
    saved = {k: v for k, v in saved.items() if k in p.manifest.settings}
    for key in (k for k, v in body.items() if v is None):
        saved.pop(key, None)                             # null: vuelve al valor por defecto
    saved.update(clean)
    await store.kv_set(plugin_settings.kv_key(plugin_id), saved)
    return envelope({"id": plugin_id, "values": plugin_settings.merged(p.manifest.settings, saved), "saved": saved})


class EnabledIn(BaseModel):
    enabled: bool


@admin_router.put("/plugins/{plugin_id}/enabled", responses=ok(dict))
async def plugin_enabled(plugin_id: str, body: EnabledIn, request: Request):
    """Activa o desactiva un plugin. Se aplica al reiniciar el servidor (cargar en caliente no es seguro)."""
    p = _plugin(request, plugin_id)
    settings = request.app.state.settings
    off = plugin_settings.set_enabled(settings.data_dir, plugin_id, body.enabled)
    desired = plugin_id not in off and plugin_id not in settings.disabled_plugins
    return envelope({"id": plugin_id, "enabled_desired": desired, "status": p.status,
                     "restart_pending": desired != (p.status != "disabled"),
                     "disabled_by_env": plugin_id in settings.disabled_plugins})

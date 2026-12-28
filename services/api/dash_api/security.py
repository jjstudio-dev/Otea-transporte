"""Autenticación y autorización de la API.

Quién llama:
- `key`: una API key (`Authorization: Bearer dt_…` o `X-API-Key`), con sus scopes y su rate limit.
- `owner`: el dueño, desde la web, con la cookie de sesión firmada (tiene todos los scopes).
- `local`: autenticación desactivada (solo se admite en loopback, `DT_AUTH=off` o `auto` en 127.0.0.1).

Cada router declara el scope que exige al incluirse (`require(...)`): GET/HEAD piden el de lectura y el
resto de métodos, `admin`. Los routers de los plugins heredan `provides.route_scope` de su manifiesto.
"""

import math
import secrets
import time
from dataclasses import dataclass, field

from fastapi import Depends, WebSocketException
from starlette.requests import HTTPConnection

from dash_core.auth import (
    TokenBucketLimiter,
    grants,
    hash_password,
    hash_token,
    is_ip,
    is_loopback,
    sign_session,
    verify_password,
    verify_session,
)
from dash_core.errors import ApiError
from dash_core.store import Store
from dash_core.timeutil import iso, utcnow

COOKIE = "dt_session"
OWNER_KV = "auth.owner"
SECRET_KV = "auth.session_secret"
TOUCH_EVERY_S = 60          # last_used_at se actualiza como mucho una vez por minuto y key
LOGIN_ATTEMPTS_PER_MIN = 10
READ_METHODS = {"GET", "HEAD"}


@dataclass(frozen=True)
class Principal:
    kind: str                       # key | owner | local
    scopes: frozenset[str] = field(default_factory=frozenset)
    key_id: str | None = None
    name: str | None = None


LOCAL = Principal("local", frozenset({"admin"}))
OWNER = Principal("owner", frozenset({"admin"}), name="owner")


# ------------------------------------------------------------------ dueño y sesión
async def get_owner(store: Store) -> dict | None:
    return await store.kv_get(OWNER_KV)


async def set_owner_password(store: Store, password: str) -> None:
    """Guarda el hash argon2id. Cambiar la contraseña invalida todas las sesiones abiertas."""
    await store.kv_set(OWNER_KV, {"hash": hash_password(password), "changed_at": iso(utcnow()),
                                  "session_epoch": secrets.token_hex(8)})


async def ensure_initial_password(store: Store, password: str | None) -> bool:
    """DT_PASSWORD (Docker): fija la primera contraseña. Si ya hay una, no la toca. ValueError si es corta."""
    if not password or await get_owner(store) is not None:
        return False
    await set_owner_password(store, password)
    return True


def setup_open(app_state) -> bool:
    """¿Se puede crear aún la primera contraseña desde la web? Solo durante un rato tras arrancar, para que una
    instalación olvidada sin contraseña no quede a merced del primero que la encuentre."""
    started = getattr(app_state, "started_at", None)
    window = app_state.settings.setup_window_min * 60
    return started is not None and time.monotonic() - started < window


async def session_secret(store: Store) -> bytes:
    value = await store.kv_get(SECRET_KV)
    if not value:
        value = secrets.token_hex(32)
        await store.kv_set(SECRET_KV, value)
    return bytes.fromhex(value)


async def check_owner_password(store: Store, password: str) -> dict | None:
    owner = await get_owner(store)
    if owner and verify_password(owner["hash"], password):
        return owner
    return None


async def issue_session(store: Store, owner: dict, hours: int) -> str:
    payload = {"v": 1, "epoch": owner["session_epoch"], "exp": int(time.time()) + hours * 3600}
    return sign_session(payload, await session_secret(store))


# ------------------------------------------------------------------ autenticación
def _limiter(request: HTTPConnection) -> TokenBucketLimiter:
    state = request.app.state
    if getattr(state, "rate_limiter", None) is None:
        state.rate_limiter = TokenBucketLimiter()
    return state.rate_limiter


WS_TOKEN_PREFIX = "dt.token."  # WebSocket desde el navegador: Sec-WebSocket-Protocol: dt.v1, dt.token.<token>


def _token(request: HTTPConnection) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    for proto in request.headers.get("sec-websocket-protocol", "").split(","):
        if proto.strip().startswith(WS_TOKEN_PREFIX):
            return proto.strip()[len(WS_TOKEN_PREFIX):] or None
    return request.headers.get("x-api-key") or None


def client_ip(request: HTTPConnection) -> str:
    return request.client.host if request.client else "?"


def rate_limit(request: HTTPConnection, bucket: str, per_min: int) -> None:
    wait = _limiter(request).hit(bucket, per_min)
    if wait > 0:
        seconds = max(1, math.ceil(wait))
        raise ApiError(429, "RATE_LIMITED", "Demasiadas peticiones; espera antes de reintentar",
                       {"retry_after": seconds}, headers={"Retry-After": str(seconds)})


async def authenticate(request: HTTPConnection) -> Principal:
    cached = getattr(request.state, "principal", None)
    if cached is not None:
        return cached
    app = request.app.state
    settings = app.settings
    if not settings.auth_enabled:
        # Defensa en profundidad: aunque alguien lance uvicorn a mano en 0.0.0.0, sin auth solo se atiende loopback
        server = request.scope.get("server")
        host = server[0] if server else None
        if is_ip(host) and not is_loopback(host):
            raise ApiError(403, "FORBIDDEN", "Autenticación desactivada: solo se aceptan conexiones locales")
        principal = LOCAL
    elif token := _token(request):
        key = await app.store.find_api_key(hash_token(token))
        if key is None or key["revoked"]:
            raise ApiError(401, "UNAUTHENTICATED", "API key inválida o revocada")
        rate_limit(request, f"key:{key['id']}", key["rate_per_min"] or settings.rate_limit_per_min)
        touched = getattr(app, "key_touched", None)
        if touched is None:
            touched = app.key_touched = {}
        if time.monotonic() - touched.get(key["id"], -1e9) > TOUCH_EVERY_S:
            touched[key["id"]] = time.monotonic()
            await app.store.touch_api_key(key["id"])
        principal = Principal("key", frozenset(key["scopes"]), key["id"], key["name"])
    elif (cookie := request.cookies.get(COOKIE)) and await _valid_session(app.store, cookie):
        principal = OWNER
    else:
        raise ApiError(401, "UNAUTHENTICATED",
                       "Falta autenticación: API key (Authorization: Bearer …) o sesión de la web",
                       headers={"WWW-Authenticate": "Bearer"})
    request.state.principal = principal
    return principal


async def _valid_session(store: Store, cookie: str) -> bool:
    payload = verify_session(cookie, await session_secret(store))
    owner = await get_owner(store) if payload else None
    return bool(owner and payload.get("epoch") == owner.get("session_epoch"))


def require(read_scope: str | None, write_scope: str = "admin"):
    """Dependencia de router: scope de lectura para GET/HEAD y `write_scope` para el resto."""

    async def dependency(request: HTTPConnection) -> Principal:
        websocket = request.scope["type"] == "websocket"
        try:
            principal = await authenticate(request)
            required = read_scope if websocket or request.scope.get("method") in READ_METHODS else write_scope
            if not grants(principal.scopes, required):
                raise ApiError(403, "INSUFFICIENT_SCOPE", f"Falta el scope {required}", {"required": required})
        except ApiError as exc:
            if websocket:  # 1008 = violación de política (credenciales o scope)
                raise WebSocketException(code=1008, reason=exc.code) from exc
            raise
        return principal

    return Depends(dependency)

"""Sesión del dueño en la web. Rutas públicas: estado, entrar y salir."""

import asyncio

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from dash_core.envelope import envelope
from dash_core.errors import ApiError
from dash_core.responses import AuthResult, AuthStatus, ok

from ..security import (
    COOKIE,
    LOGIN_ATTEMPTS_PER_MIN,
    _valid_session,
    check_owner_password,
    client_ip,
    get_owner,
    issue_session,
    rate_limit,
    set_owner_password,
    setup_open,
)

router = APIRouter(prefix="/auth", tags=["auth"])


_setup_lock = asyncio.Lock()       # dos altas a la vez: solo gana la primera


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class SetupIn(BaseModel):
    password: str = Field(min_length=10, max_length=1024)


@router.get("/status", responses=ok(AuthStatus))
async def status(request: Request):
    """Para la web: ¿hace falta entrar? No revela nada más."""
    settings, store = request.app.state.settings, request.app.state.store
    cookie = request.cookies.get(COOKIE)
    configured = await get_owner(store) is not None
    return envelope({
        "auth_enabled": settings.auth_enabled,
        "owner_configured": configured,
        "setup_open": settings.auth_enabled and not configured and setup_open(request.app.state),
        "authenticated": (not settings.auth_enabled) or bool(cookie and await _valid_session(store, cookie)),
    })


@router.post("/login", responses=ok(AuthResult))
async def login(body: LoginIn, request: Request, response: Response):
    store = request.app.state.store
    rate_limit(request, f"login:{client_ip(request)}", LOGIN_ATTEMPTS_PER_MIN)
    if await get_owner(store) is None:
        raise ApiError(409, "NO_OWNER", "Todavía no hay contraseña de dueño: créala en la página de acceso")
    owner = await check_owner_password(store, body.password)
    if owner is None:
        raise ApiError(401, "UNAUTHENTICATED", "Contraseña incorrecta")
    await _start_session(request, response, owner)
    return envelope({"authenticated": True})


async def _start_session(request: Request, response: Response, owner: dict) -> None:
    store, settings = request.app.state.store, request.app.state.settings
    response.set_cookie(COOKIE, await issue_session(store, owner, settings.session_hours),
                        max_age=settings.session_hours * 3600, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/")


@router.post("/setup", responses=ok(AuthResult))
async def setup(body: SetupIn, request: Request, response: Response):
    """Primera contraseña del dueño, desde la web. Solo si no hay ninguna y durante un rato tras arrancar."""
    store, settings = request.app.state.store, request.app.state.settings
    rate_limit(request, f"setup:{client_ip(request)}", LOGIN_ATTEMPTS_PER_MIN)
    if not settings.auth_enabled:
        raise ApiError(409, "AUTH_DISABLED", "Este servidor no usa contraseña")
    async with _setup_lock:
        if await get_owner(store) is not None:
            raise ApiError(409, "OWNER_EXISTS", "Ya hay una contraseña de dueño")
        if not setup_open(request.app.state):
            raise ApiError(403, "SETUP_CLOSED",
                           "El plazo para crear la contraseña ha terminado: reinicia Otea y vuelve a entrar")
        await set_owner_password(store, body.password)
    await _start_session(request, response, await get_owner(store))
    return envelope({"authenticated": True})


@router.post("/logout", responses=ok(AuthResult))
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/", samesite="strict", httponly=True)
    return envelope({"authenticated": False})

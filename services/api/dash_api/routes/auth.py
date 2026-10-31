"""Sesión del dueño en la web. Rutas públicas: estado, entrar y salir."""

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
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


@router.get("/status", responses=ok(AuthStatus))
async def status(request: Request):
    """Para la web: ¿hace falta entrar? No revela nada más."""
    settings, store = request.app.state.settings, request.app.state.store
    cookie = request.cookies.get(COOKIE)
    return envelope({
        "auth_enabled": settings.auth_enabled,
        "owner_configured": await get_owner(store) is not None,
        "authenticated": (not settings.auth_enabled) or bool(cookie and await _valid_session(store, cookie)),
    })


@router.post("/login", responses=ok(AuthResult))
async def login(body: LoginIn, request: Request, response: Response):
    store, settings = request.app.state.store, request.app.state.settings
    rate_limit(request, f"login:{client_ip(request)}", LOGIN_ATTEMPTS_PER_MIN)
    if await get_owner(store) is None:
        raise ApiError(409, "NO_OWNER", "No hay contraseña de dueño: ejecuta `dash-tiempo user set-password`")
    owner = await check_owner_password(store, body.password)
    if owner is None:
        raise ApiError(401, "UNAUTHENTICATED", "Contraseña incorrecta")
    response.set_cookie(COOKIE, await issue_session(store, owner, settings.session_hours),
                        max_age=settings.session_hours * 3600, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/")
    return envelope({"authenticated": True})


@router.post("/logout", responses=ok(AuthResult))
async def logout(response: Response):
    response.delete_cookie(COOKIE, path="/", samesite="strict", httponly=True)
    return envelope({"authenticated": False})

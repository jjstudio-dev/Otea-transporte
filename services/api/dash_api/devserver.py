"""Servidor de desarrollo sin Docker: la web en / y la API en /v1 (igual que Caddy en producción).

Uso: python tasks.py dev   →   http://127.0.0.1:8000
Sin PostgreSQL ni Redis, /v1/ready indica "sin conexión" y el resto funciona.
El alias obsoleto `/api/v1` se retiró en la v0.10.0: ahora responde 404.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.applications import Starlette
from starlette.routing import Mount

from dash_core.paths import bundled_web_dir

from .main import app_factory

_REPO_WEB = Path(__file__).resolve().parents[3] / "apps" / "web" / "static"
WEB_DIR = _REPO_WEB if _REPO_WEB.is_dir() else (bundled_web_dir() or _REPO_WEB)  # wheel: dash_tiempo_web
API_DOCS = ("/docs", "/docs/oauth2-redirect", "/openapi.json")  # Swagger de la API (solo en dev)

# CSP de la web: todo el código es propio (vendor/). Fuera solo quedan datos:
# el estilo vectorial 2D de OpenFreeMap y los 3D Tiles opcionales de Cesium ion/Google.
# 'unsafe-eval': knockout (widgets de CesiumJS); blob:: los workers de Cesium;
# 'unsafe-inline' en estilos: las plantillas de la web.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-eval' blob:; worker-src 'self' blob:; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://tiles.openfreemap.org; "
       "font-src 'self' data:; connect-src 'self' https://tiles.openfreemap.org https://api.cesium.com "
       "https://assets.ion.cesium.com https://tile.googleapis.com; object-src 'none'; base-uri 'self'; "
       "form-action 'self'; frame-ancestors 'none'")
WEB_HEADERS = [(b"content-security-policy", CSP.encode()), (b"x-content-type-options", b"nosniff"),
               (b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"DENY")]


class DevServer:
    """App ASGI raíz: /v1 → API (sin reescribir la ruta), resto → web."""

    def __init__(self, api: FastAPI, web) -> None:
        self.api, self.web = api, web

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":  # el lifespan es el de la API (planificador, plugins)
            return await self.api(scope, receive, send)
        path: str = scope.get("path", "")
        if path == "/v1" or path.startswith("/v1/") or path in API_DOCS:
            return await self.api(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *WEB_HEADERS]}
            await send(message)

        return await self.web(scope, receive, send_with_headers)


def web_app(directory: Path = WEB_DIR) -> Starlette:
    """Web estática dentro de una app Starlette, para que un fichero inexistente responda 404 y no 500."""
    return Starlette(routes=[Mount("/", StaticFiles(directory=directory, html=True), name="web")])


def dev_factory() -> DevServer:
    return DevServer(app_factory(), web_app())

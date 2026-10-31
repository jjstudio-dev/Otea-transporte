"""Catálogo de capas y proxy de teselas con caché en disco."""

import asyncio
import re
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, Request, Response

from dash_core.envelope import envelope
from dash_core.errors import ApiError, SourceUnavailable
from dash_core.layers import FRAME_ID_RE, TIME_RE, FrameIndex, default_time, upstream_url, valid_tile
from dash_core.responses import FrameOut, Layer, ok

router = APIRouter(tags=["layers"])
TILE_RESPONSES = {200: {"content": {t: {} for t in ("image/png", "image/jpeg", "image/webp")}, "description": "Tesela"},
                  204: {"description": "Fuera de rango o sin datos"}}
_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
# Algunos WMS renderizan cada tesela al pedirla (EUMETSAT GeoColour: 4-12 s, medido el 29-10-2026); con los 10 s
# generales dábamos 502 a teselas que iban a llegar
TILE_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
YEAR_S = 31536000


@router.get("/layers", responses=ok(list[Layer]))
async def layers(request: Request):
    now = time.time()
    items = []
    for layer, _ in request.app.state.registry.layers().values():
        d = layer.public()
        d["default_time"] = default_time(layer, now)
        items.append(d)
    return envelope(sorted(items, key=lambda d: (d["group"], d["title"])))


def _layer(request: Request, layer_id: str):
    found = request.app.state.registry.layers().get(layer_id)
    if not found:
        raise ApiError(404, "NOT_FOUND", f"Capa desconocida: {layer_id}")
    return found


async def _frames(request: Request, layer, ctx):
    index = getattr(request.app.state, "frame_index", None)
    if index is None:
        index = request.app.state.frame_index = FrameIndex()
    try:
        return await index.frames(layer, ctx.frame_resolvers.get(layer.id), time.time())
    except Exception as exc:  # noqa: BLE001 - el plugin no pudo resolver la lista y no hay una anterior
        raise SourceUnavailable(layer.plugin_id, f"{type(exc).__name__}: {exc}") from exc


@router.get("/layers/{layer_id}/frames", responses=ok(list[FrameOut]))
async def layer_frames(layer_id: str, request: Request):
    """Fotogramas de una capa con tiempo, del más antiguo al más reciente.

    En las capas `date`/`datetime` el id es la propia hora (`?time=`); en las `frames`, un id opaco (`?frame=`).
    """
    layer, ctx = _layer(request, layer_id)
    frames = await _frames(request, layer, ctx)
    param = "frame" if layer.time == "frames" else "time"      # nombre del parámetro de /v1/tiles
    return envelope([f.public() for f in frames], sources=[layer.plugin_id], param=param)


@router.get("/tiles/{layer_id}/{z}/{x}/{y}", responses=TILE_RESPONSES)
async def tile(layer_id: str, z: int, x: int, y: int, request: Request):
    """?time= (fecha o fecha-hora UTC) en las capas con dimensión temporal; ?frame= en las capas por fotogramas."""
    layer, ctx = _layer(request, layer_id)
    if not valid_tile(z, x, y, layer):
        return Response(status_code=204)
    t = request.query_params.get("time")
    frame = None
    if layer.time == "frames":
        t = request.query_params.get("frame")
        if t is not None and not FRAME_ID_RE.match(t):
            raise ApiError(400, "INVALID_PARAMETER", "frame inválido")
        try:
            frames = await _frames(request, layer, ctx)
        except SourceUnavailable:
            frames = []
        frame = next((f for f in frames if f.id == t), None) if t else (frames[-1] if frames else None)
        if frame is not None:
            t = frame.id
        elif not t:
            raise SourceUnavailable(layer.plugin_id, "sin fotogramas")
    elif layer.time == "none":
        t = None
    elif not t:
        t = default_time(layer, time.time())
    elif not TIME_RE.match(t):
        raise ApiError(400, "INVALID_PARAMETER", "time inválido")

    cache_dir: Path = request.app.state.settings.data_dir / "tiles" / layer_id / re.sub(r"[^0-9A-Za-z-]", "", t or "na")
    path = cache_dir / str(z) / str(x) / f"{y}.tile"
    # Con hora o fotograma explícitos la URL identifica una imagen fija: el navegador puede guardarla todo su ttl
    pinned = bool(request.query_params.get("time") or request.query_params.get("frame"))
    if path.exists() and (time.time() - path.stat().st_mtime) < layer.ttl_s:
        return await _serve(path, layer, cached=True, pinned=pinned)
    if layer.time == "frames" and frame is None:
        # Fotograma que ya no está en la lista: solo vale lo que haya en la caché
        if path.exists():
            return await _serve(path, layer, cached=True, stale=True, pinned=pinned)
        raise ApiError(404, "NOT_FOUND", f"Fotograma desconocido: {t}", {"layer": layer_id})
    try:
        got = await _download(request, ctx, path, upstream_url(layer, z, x, y, t, frame))
        if got is None:
            return Response(status_code=204)
        return await _serve(path, layer, cached=False, pinned=pinned)
    except Exception as exc:  # noqa: BLE001 - sin conexión: servir lo cacheado aunque esté caducado
        if path.exists():
            return await _serve(path, layer, cached=True, stale=True, pinned=pinned)
        raise ApiError(502, "SOURCE_UNAVAILABLE", f"Tesela no disponible: {type(exc).__name__}",
                       {"layer": layer_id}) from exc


def _store_tile(path: Path, ctype: str, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".ctype").write_text(ctype)
    path.write_bytes(content)


async def _fetch_tile(ctx, path: Path, url: str) -> bool:
    """Descarga una tesela y la guarda en disco (sin bloquear el bucle). False si el proveedor da 404."""
    resp = await ctx.http.request("GET", url, timeout=TILE_TIMEOUT)
    if resp.status_code == 404:
        return False
    resp.raise_for_status()
    ctype = resp.headers.get("content-type", "").split(";")[0]
    if not ctype.startswith("image/"):
        raise ValueError(f"respuesta no es imagen: {ctype}")
    await asyncio.to_thread(_store_tile, path, ctype, resp.content)
    return True


async def _download(request: Request, ctx, path: Path, url: str) -> bool | None:
    """Une las peticiones simultáneas de la misma tesela en una sola descarga (el navegador repite las que cancela al
    mover el mapa). `shield`: si el cliente se va, la descarga sigue y la tesela queda en caché para el siguiente."""
    flights: dict[Path, asyncio.Task] | None = getattr(request.app.state, "tile_flights", None)
    if flights is None:
        flights = request.app.state.tile_flights = {}
    task = flights.get(path)
    if task is None:
        task = flights[path] = asyncio.ensure_future(_fetch_tile(ctx, path, url))

        def _done(t: asyncio.Task) -> None:
            flights.pop(path, None)
            if not t.cancelled():
                t.exception()                   # se consulta aquí: nadie más lo hará si el cliente ya se fue
        task.add_done_callback(_done)
    return await asyncio.shield(task) or None


def _read_tile(path: Path) -> tuple[bytes, str]:
    ctype_file = path.with_suffix(".ctype")
    return path.read_bytes(), ctype_file.read_text() if ctype_file.exists() else "image/png"


async def _serve(path: Path, layer, *, cached: bool, stale: bool = False, pinned: bool = False) -> Response:
    content, ctype = await asyncio.to_thread(_read_tile, path)
    max_age = min(layer.ttl_s, YEAR_S if pinned else 86400)
    headers = {"Cache-Control": f"public, max-age={max_age}", "X-Cache": "HIT" if cached else "MISS"}
    if stale:
        headers["X-Stale"] = "1"
    return Response(content, media_type=ctype, headers=headers)

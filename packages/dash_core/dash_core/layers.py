"""Capas raster declaradas por plugins y servidas por el proxy de teselas del core.

El proxy oculta keys, respeta límites, cachea en disco y, sin conexión, sirve lo cacheado.
Las capas `time: frames` tienen una URL distinta por fotograma, que resuelve el plugin.
"""

import math
import re
from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import BaseModel, Field, model_validator

TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?Z?)?$")
FRAME_ID_RE = re.compile(r"^[A-Za-z0-9:_.-]{1,64}$")
STEPS = {"date": 10, "datetime": 18}   # pasos que se ofrecen en las capas con fecha u hora


class LayerSpec(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$")
    title: str
    group: str                      # base | clouds | satellite | radar | hazards | context
    kind: Literal["xyz", "wms"]
    url: str = ""                   # xyz: plantilla con {z} {x} {y} y opcional {time}; wms: endpoint
    wms_layers: str | None = None
    wms_version: str = "1.3.0"
    wms_format: str = "image/png"
    min_zoom: int = 0
    max_zoom: int = 18
    tile_size: int = 256
    ttl_s: int = 3600
    attribution: str
    time: Literal["none", "date", "datetime", "frames"] = "none"
    time_step_s: int | None = None  # 600 para geoestacionarios, 86400 diario
    time_lag_s: int = 0             # retraso típico de publicación
    frames_ttl_s: int = 300         # cada cuánto se vuelve a pedir la lista de fotogramas (time: frames)
    opacity: float = 1.0
    default_on: bool = False
    plugin_id: str = ""             # lo rellena el core

    @model_validator(mode="after")
    def _url_required(self):
        if self.time == "frames":
            if self.kind != "xyz":
                raise ValueError("time: frames solo admite kind: xyz")
        elif not self.url:
            raise ValueError("url es obligatoria salvo en las capas time: frames")
        return self

    def public(self) -> dict:
        d = self.model_dump(exclude={"url", "wms_layers", "wms_version", "wms_format", "frames_ttl_s"})
        d["tiles"] = f"/v1/tiles/{self.id}/{{z}}/{{x}}/{{y}}"
        d["frames_url"] = f"/v1/layers/{self.id}/frames" if self.time != "none" else None
        return d


class LayerFrame(BaseModel):
    """Un fotograma de una capa con tiempo. En `time: frames`, `url` es la plantilla xyz de ese fotograma."""

    id: str = Field(pattern=FRAME_ID_RE.pattern)
    time: str                       # instante ISO UTC con Z
    url: str | None = None

    @model_validator(mode="after")
    def _template(self):
        if self.url is not None and not all(k in self.url for k in ("{z}", "{x}", "{y}")):
            raise ValueError("la plantilla del fotograma necesita {z}, {x} e {y}")
        return self

    def public(self) -> dict:
        return {"id": self.id, "time": self.time}


FrameResolver = Callable[[], Awaitable[list[LayerFrame | dict]]]


def tile_bounds_3857(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    origin = 20037508.342789244
    size = 2 * origin / (2 ** z)
    minx = -origin + x * size
    maxy = origin - y * size
    return minx, maxy - size, minx + size, maxy


def upstream_url(layer: LayerSpec, z: int, x: int, y: int, time: str | None,
                 frame: LayerFrame | None = None) -> str:
    if frame is not None:
        return frame.url.format(z=z, x=x, y=y)
    if layer.kind == "xyz":
        return layer.url.format(z=z, x=x, y=y, time=time or "")
    minx, miny, maxx, maxy = tile_bounds_3857(z, x, y)
    srs = "crs" if layer.wms_version == "1.3.0" else "srs"
    params = (f"service=WMS&version={layer.wms_version}&request=GetMap&layers={layer.wms_layers}&styles="
              f"&{srs}=EPSG:3857&bbox={minx},{miny},{maxx},{maxy}&width={layer.tile_size}&height={layer.tile_size}"
              f"&format={layer.wms_format}&transparent=true")
    if time:
        params += f"&time={time}"
    sep = "&" if "?" in layer.url else "?"
    return f"{layer.url}{sep}{params}"


def valid_tile(z: int, x: int, y: int, layer: LayerSpec) -> bool:
    return layer.min_zoom <= z <= layer.max_zoom and 0 <= x < 2 ** z and 0 <= y < 2 ** z


def default_time(layer: LayerSpec, now_epoch: float) -> str | None:
    if layer.time not in STEPS:     # none o frames (el último fotograma lo da FrameIndex)
        return None
    from datetime import UTC, datetime
    step = layer.time_step_s or 86400
    t = math.floor((now_epoch - layer.time_lag_s) / step) * step
    dt = datetime.fromtimestamp(t, UTC)
    return dt.strftime("%Y-%m-%d") if layer.time == "date" else dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def time_steps(layer: LayerSpec, now_epoch: float) -> list[LayerFrame]:
    """Pasos de una capa `date`/`datetime`, del más antiguo al más reciente (el id es la propia hora)."""
    if layer.time not in STEPS:
        return []
    from datetime import UTC, datetime
    step = layer.time_step_s or 86400
    last = math.floor((now_epoch - layer.time_lag_s) / step) * step      # el mismo redondeo que default_time
    n = STEPS[layer.time]
    out = []
    for i in range(n):
        t = datetime.fromtimestamp(last - (n - 1 - i) * step, UTC)
        tid = t.strftime("%Y-%m-%d") if layer.time == "date" else t.strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(LayerFrame(id=tid, time=t.strftime("%Y-%m-%dT%H:%M:%SZ")))
    return out


class FrameIndex:
    """Lista de fotogramas por capa, cacheada `frames_ttl_s`. Sin red, devuelve la última lista conocida."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, list[LayerFrame]]] = {}

    async def frames(self, layer: LayerSpec, resolver: FrameResolver | None, now_epoch: float) -> list[LayerFrame]:
        if layer.time in STEPS:
            return time_steps(layer, now_epoch)
        if layer.time != "frames" or resolver is None:
            return []
        hit = self._cache.get(layer.id)
        if hit and now_epoch - hit[0] < layer.frames_ttl_s:
            return hit[1]
        try:
            items = [f if isinstance(f, LayerFrame) else LayerFrame(**f) for f in await resolver()]
            if any(f.url is None for f in items):
                raise ValueError("un fotograma de una capa time: frames necesita url")
        except Exception:
            if hit:
                return hit[1]
            raise
        items.sort(key=lambda f: f.time)
        self._cache[layer.id] = (now_epoch, items)
        return items

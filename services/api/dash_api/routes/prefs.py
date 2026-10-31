"""Preferencias de la instancia: qué se ve en cada página y cómo. Son del dueño de la instancia y se
guardan en `kv`, así que las comparten el PC, el móvil y las apps. El tema es por dispositivo y no va aquí."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from dash_core.envelope import envelope
from dash_core.responses import ok

router = APIRouter(tags=["prefs"])
KEY = "prefs"
WidgetId = Field(min_length=1, max_length=120)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PagePrefs(_Strict):
    """Widgets de una página. `order` manda sobre el `order` del widget; los que no están van detrás."""
    order: list[str] = Field(default_factory=list, max_length=200)
    hidden: list[str] = Field(default_factory=list, max_length=200)
    size: dict[str, Literal["s", "m", "l"]] = Field(default_factory=dict, max_length=200)


class PanelPrefs(_Strict):
    nearby_enabled: bool = True                       # «Lo importante cerca» arriba del Panel
    nearby_max: int = Field(6, ge=1, le=20)
    nearby_min_level: Literal["yellow", "orange", "red"] = "yellow"
    world_enabled: bool = True                        # «España y mundo», plegable
    digest_enabled: bool = True                       # parte del día (/v1/digest), destacado desde digest_time
    digest_time: str = Field("08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class DisplayPrefs(_Strict):
    temperature: Literal["c", "f"] = "c"
    wind: Literal["kmh", "ms", "kn"] = "kmh"
    time: Literal["local", "utc"] = "local"
    density: Literal["comfortable", "compact"] = "comfortable"


class Prefs(_Strict):
    version: Literal[1] = 1
    pages: dict[str, PagePrefs] = Field(default_factory=dict, max_length=30)
    panel: PanelPrefs = Field(default_factory=PanelPrefs)
    display: DisplayPrefs = Field(default_factory=DisplayPrefs)


async def load_prefs(store) -> Prefs:
    """Lo guardado sobre los valores por defecto; si ya no encaja (una versión vieja), los valores por defecto."""
    raw = await store.kv_get(KEY)
    try:
        return Prefs.model_validate(raw or {})
    except ValueError:
        return Prefs()


@router.get("/prefs", responses=ok(Prefs), summary="Preferencias de la instancia (páginas, Panel y unidades)")
async def read_prefs(request: Request):
    return envelope((await load_prefs(request.app.state.store)).model_dump())


@router.put("/prefs", responses=ok(Prefs), summary="Guarda las preferencias (sustituye todas)")
async def write_prefs(body: Prefs, request: Request):
    await request.app.state.store.kv_set(KEY, body.model_dump())
    return envelope(body.model_dump())

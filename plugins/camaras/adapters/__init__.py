"""Registro de adaptadores de cámaras. Añadir un proveedor = un módulo nuevo aquí y su entrada en ADAPTERS."""

from types import ModuleType

from . import (
    avamet,
    cantur,
    catalunya,
    dgt,
    euskadi,
    iac_gtc,
    madrid,
    malaga,
    meteogalicia,
    osm_webcams,
    sierranevada,
    turisme_cv,
    valencia,
)
from .base import Provider

ADAPTERS: dict[str, ModuleType] = {
    m.PROVIDER.id: m for m in (avamet, cantur, catalunya, dgt, euskadi, iac_gtc, madrid, malaga, meteogalicia,
                               osm_webcams, sierranevada, turisme_cv, valencia)}


def providers() -> list[Provider]:
    return [m.PROVIDER for m in ADAPTERS.values()]


async def fetch(provider_id: str, http) -> list[dict]:
    mod = ADAPTERS[provider_id]
    if hasattr(mod, "fetch"):
        return await mod.fetch(http)
    resp = await http.get(mod.PROVIDER.catalog_url)
    resp.raise_for_status()
    return mod.parse(resp.content)

"""Adaptador Sierra Nevada (Pradollano): una imagen estática, sin licencia: desactivada, con crédito y enlace."""

from typing import Any

from .base import LINK, Provider, camera

PROVIDER = Provider(
    id="sierranevada", name="Sierra Nevada (Pradollano)", credit="Cámara de Pradollano · Sierra Nevada",
    license="Sin licencia de reutilización: solo crédito y enlace", link="https://sierranevada.es/",
    hosts=("recursos.sierranevada.es",), default_enabled=False, kind=LINK)


async def fetch(http) -> list[dict[str, Any]]:  # noqa: ARG001  (catálogo fijo: una sola cámara)
    return [camera(PROVIDER, "pradollano", "Pradollano", 37.0955, -3.3965,
                   "https://recursos.sierranevada.es/_extras/fotos_camaras/pradollano/snap_c1.jpg")]

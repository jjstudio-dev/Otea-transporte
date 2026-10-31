"""Adaptador IAC/GTC (Roque de los Muchachos): imagen del cenit, sin licencia: desactivada, con crédito y enlace."""

from typing import Any

from .base import LINK, Provider, camera

PROVIDER = Provider(
    id="iac_gtc", name="IAC/GTC (Roque de los Muchachos)",
    credit="Instituto de Astrofísica de Canarias · Gran Telescopio Canarias",
    license="Sin licencia de reutilización: solo crédito y enlace", link="https://atmosportal.gtc.iac.es/",
    hosts=("atmosportal.gtc.iac.es",), default_enabled=False, kind=LINK)


async def fetch(http) -> list[dict[str, Any]]:  # noqa: ARG001  (catálogo fijo: una sola cámara)
    return [camera(PROVIDER, "cenit", "Roque de los Muchachos (cenit)", 28.7569, -17.8920,
                   "https://atmosportal.gtc.iac.es/img/lastzenith.jpg")]

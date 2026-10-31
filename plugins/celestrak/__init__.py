"""Satélites: elementos orbitales de CelesTrak (formato 3LE) para propagar en el navegador (satellite.js).

CelesTrak pide no descargar el mismo grupo más de una vez cada 2 h: caché de 6 h en el almacén
(funciona offline con la última copia; los TLE mantienen precisión útil varios días).
"""

from typing import Literal

import httpx
from fastapi import APIRouter

from dash_core.sdk import CoreContext, LicenseNotice, Plugin, SourceUnavailable, envelope

SOURCE = "celestrak"
GROUPS = ("stations", "visual", "weather", "noaa", "gnss", "galileo", "science", "geo", "military",
          "resource", "sarsat", "amateur", "starlink", "last-30-days")
PREFETCH = ("stations", "visual", "weather", "gnss", "military")
TTL_S = 6 * 3600
NOTICE = LicenseNotice(source=SOURCE, license="CelesTrak terms", text="Orbital data: CelesTrak",
                       url="https://celestrak.org/")
Group = Literal[GROUPS]


def parse_3le(text: str) -> list[dict]:
    """'NOMBRE / línea 1 / línea 2' por satélite -> lista de dicts (las líneas TLE intactas)."""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    out = []
    for i in range(0, len(lines) - 2, 3):
        name, l1, l2 = lines[i], lines[i + 1], lines[i + 2]
        if l1.startswith("1 ") and l2.startswith("2 "):
            out.append({"name": name.removeprefix("0 ").strip(), "norad": int(l1[2:7]), "line1": l1, "line2": l2})
    return out


class CelesTrakPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("prefetch", self.prefetch, "15 */6 * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/gp", summary="Elementos orbitales de un grupo: [{name, norad, line1, line2}]")
        async def gp(group: Group = "stations"):
            data, stale = await self.get_group(group)
            return envelope(data, sources=[SOURCE], license_notices=[NOTICE], total_count=len(data),
                            warnings=["Datos de una descarga anterior (sin conexión)"] if stale else [])

        ctx.add_router(router)

    async def get_group(self, group: str) -> tuple[list, bool]:
        store = self.ctx.store
        snap = await store.get_snapshot(SOURCE, f"gp:{group}")
        if snap:
            return snap["data"], False
        try:
            async with self.ctx.ingest(SOURCE, f"gp:{group}") as run:
                resp = await self.ctx.http.get("https://celestrak.org/NORAD/elements/gp.php",
                                               params={"GROUP": group, "FORMAT": "3le"})
                run.calls += 1
                resp.raise_for_status()
                data = parse_3le(resp.text)
                run.result.read = run.result.accepted = len(data)
            await store.put_snapshot(SOURCE, f"gp:{group}", data, TTL_S)
            return data, False
        except (httpx.HTTPError, ValueError) as exc:
            old = await store.get_snapshot(SOURCE, f"gp:{group}", allow_expired=True)
            if old:
                return old["data"], True
            raise SourceUnavailable(SOURCE, type(exc).__name__) from exc

    async def prefetch(self) -> None:
        for group in PREFETCH:
            await self.get_group(group)


def create_plugin() -> Plugin:
    return CelesTrakPlugin()

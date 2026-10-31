"""MeshCore: nodos de la red de radio en España, desde el listado público de map.meshcore.io.

`GET https://map.meshcore.io/api/v1/nodes` (verificado el 29-10-2026) devuelve todos los nodos del mundo (69.156 ese
día; 54 MB descomprimidos, 18 MB con gzip) y no admite filtros. Se baja cada 12 h, se queda lo de España y se guarda
como instantánea; no hay historial. El cliente HTTP del plugin corta en 20 MB por defecto: aquí se sube el límite solo
para este plugin.

Dos ediciones con el mismo código (ajuste `limited`): la local lo muestra todo y la de Pages (activada en
infrastructure/pages/pages.yaml) solo los nodos fijos, sin clave pública ni parámetros de radio.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query

from dash_core.sdk import (
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    parse_iso,
    utcnow,
)

from .normalize import INFRA, KINDS, Spain, public_view, spanish_nodes

SOURCE = "meshcore"
PRODUCT = "realtime"
FEED = "https://map.meshcore.io/api/v1/nodes"
SNAPSHOT_TTL_S = 400 * 86400        # si el mapa cae se sigue enseñando el último listado
MAX_FEED_BYTES = 256 * 1024 * 1024
NOTICE = LicenseNotice(
    source=SOURCE, license="Sin condiciones publicadas (datos subidos por los usuarios de MeshCore)",
    text="Datos del mapa de MeshCore (map.meshcore.io). Cada posición la subió su dueño; sin permiso expreso de los "
         "autores no se redistribuye fuera de la instalación local",
    url="https://map.meshcore.io")


class MeshcorePlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self.spain = Spain.load()
        ctx.http.max_bytes = max(ctx.http.max_bytes, MAX_FEED_BYTES)
        # cada día mira si toca (update_every_days)
        ctx.add_task("realtime", self.poll, "17 3 * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/nodos", summary="Nodos MeshCore en España (completo en local, limitado en Pages)")
        async def nodes(kind: Annotated[str | None, Query(pattern="^(client|repeater|room|sensor)$")] = None,
                        bbox: Annotated[str | None, Query(description="oeste,sur,este,norte")] = None,
                        limit: Annotated[int, Query(ge=1, le=5000)] = 5000):
            opts = await ctx.plugin_settings()
            state = await self._state()
            rows = [public_view(n, limited=opts["limited"]) for n in state["nodes"]
                    if not opts["limited"] or n["kind"] in INFRA]
            if kind:
                rows = [n for n in rows if n["kind"] == kind]
            if bbox:
                w, s, e, n_ = (float(v) for v in bbox.split(","))
                rows = [n for n in rows if w <= n["lon"] <= e and s <= n["lat"] <= n_]
            counts = {k: sum(1 for n in rows if n["kind"] == k) for k in KINDS.values()}
            return envelope(rows[:limit], sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], PRODUCT),
                            total_count=len(rows), edition="limited" if opts["limited"] else "full",
                            counts=counts, fetched_at=state["fetched_at"], layer_enabled=opts["map_layer"])

        ctx.add_router(router)

    async def _state(self) -> dict:
        snap = await self.ctx.store.get_snapshot(SOURCE, "nodes", allow_expired=True)
        return snap["data"] if snap else {"fetched_at": None, "nodes": []}

    async def poll(self, now: datetime | None = None, *, force: bool = False) -> bool:
        """Baja el listado si la actualización está activada y toca. Devuelve si descargó."""
        now = now or utcnow()
        opts = await self.ctx.plugin_settings()
        if not opts["update_enabled"] and not force:
            return False
        state = await self._state()
        wait = opts["update_every_days"] * 86400
        if state["fetched_at"] and not force and (now - parse_iso(state["fetched_at"])).total_seconds() < wait:
            return False
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            resp = await self.ctx.http.get(FEED, headers={"Accept": "application/json"})
            run.calls += 1
            if resp.status_code >= 500:
                raise SourceUnavailable(SOURCE, f"HTTP {resp.status_code}")
            resp.raise_for_status()
            feed = resp.json()
            if not isinstance(feed, list):
                raise SourceUnavailable(SOURCE, "el listado ya no es una lista de nodos")
            rows = spanish_nodes(feed, self.spain, now, int(opts["max_age_days"]))
            await self.ctx.store.put_snapshot(SOURCE, "nodes", {"fetched_at": iso(now), "nodes": rows},
                                              SNAPSHOT_TTL_S)
            run.add(IngestResult(read=len(feed), accepted=len(rows)))
        return True


def create_plugin() -> Plugin:
    return MeshcorePlugin()

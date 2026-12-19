"""Aviones en vivo de OpenSky Network sobre España: complemento de adsb.lol con otra red de receptores.

La API anónima (verificada el 01-11-2026) da 400 créditos al día; una zona de 25–100 grados² cuesta 2 y de
100–400, 3. Dos zonas (Península con Baleares y Canarias) cuestan unos 4 por pasada; el intervalo se ajusta con
`X-Rate-Limit-Remaining` para no agotar el día y, tras un 429, se espera lo que pide `X-Rate-Limit-Retry-After-Seconds`.
Sirve su propio listado (`/x/opensky/aircraft`) y no toca `tracks:aircraft`, que es de adsb.lol.
"""

from datetime import timedelta

from fastapi import APIRouter

from dash_core.sdk import (
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    utcnow,
)

from .normalize import merge_boxes, normalize_states

SOURCE = "opensky"
URL = "https://opensky-network.org/api/states/all"
# (sur, oeste, norte, este): Península con Baleares y Estrecho, y Canarias
BOXES = [(35.0, -10.5, 44.5, 5.5), (27.0, -18.5, 29.7, -13.0)]
DAILY_CREDITS = 400
CREDITS_PER_PASS = 4
KV_KEY = "opensky:state"
NOTICE = LicenseNotice(source=SOURCE, license="Uso no comercial con atribución (OpenSky Network)",
                       text="Datos de vuelo: The OpenSky Network, https://opensky-network.org",
                       url="https://opensky-network.org/about/terms-of-use")


def next_interval_s(remaining: int | None) -> int:
    """Segundos hasta la próxima pasada: reparte lo que queda del día (como mucho, una pasada por minuto)."""
    if remaining is None:
        return 360
    passes = max(1, remaining // CREDITS_PER_PASS)
    return max(120, min(1800, 86400 // passes))


class OpenSkyPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("poll", self.poll, "* * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/aircraft", summary="Aviones sobre España según OpenSky")
        async def aircraft():
            live = ctx.cache.get("opensky:aircraft") or {"items": [], "updated_at": None}
            return envelope({"updated_at": live["updated_at"], "items": live["items"]},
                            total_count=len(live["items"]), sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], "states"))

        @router.get("/quota", summary="Créditos restantes y ritmo de sondeo")
        async def quota():
            return envelope(await ctx.store.kv_get(KV_KEY) or {}, sources=[SOURCE])

        ctx.add_router(router)

    async def poll(self) -> None:
        state = await self.ctx.store.kv_get(KV_KEY) or {}
        clock = utcnow()
        if clock.timestamp() < state.get("next_at", 0):
            return
        batches, remaining = [], None
        async with self.ctx.ingest(SOURCE, "states") as run:
            for south, west, north, east in BOXES:
                resp = await self.ctx.http.get(URL, params={"lamin": south, "lomin": west, "lamax": north,
                                                            "lomax": east})
                run.calls += 1
                header = resp.headers.get("x-rate-limit-remaining")
                remaining = int(header) if header and header.isdigit() else remaining
                if resp.status_code == 429:
                    wait = int(resp.headers.get("x-rate-limit-retry-after-seconds", "3600") or 3600)
                    resume = iso(clock + timedelta(seconds=wait))
                    await self.ctx.store.kv_set(KV_KEY, {"next_at": clock.timestamp() + wait, "remaining": 0,
                                                        "blocked": True, "resume_at": resume})
                    raise SourceUnavailable(SOURCE, f"cupo agotado; se reanuda en {wait // 60} min")
                if resp.status_code != 200:
                    raise SourceUnavailable(SOURCE, f"HTTP {resp.status_code}")
                batches.append(normalize_states(resp.json()))
            items = merge_boxes(batches)
            interval = next_interval_s(remaining)
            await self.ctx.store.kv_set(KV_KEY, {"next_at": clock.timestamp() + interval, "remaining": remaining,
                                                 "interval_s": interval, "blocked": False})
            self.ctx.cache.set("opensky:aircraft", {"updated_at": iso(clock), "items": items}, interval + 300)
            run.add(IngestResult(read=len(items), accepted=len(items)))


def create_plugin() -> Plugin:
    return OpenSkyPlugin()

"""Tsunamis: boletines de los centros de alerta de NOAA (PTWC de Honolulu y NTWC de Alaska).

Los feeds Atom de tsunami.gov (verificados el 01-11-2026) solo traen el último boletín de cada centro y casi siempre
es informativo («sin peligro de tsunami»). Se guarda el estado de ambos centros y solo los avisos, advertencias y
vigilancias se convierten en evento `tsunami`. Para el Mediterráneo y el Atlántico NE no hay un feed abierto
equivalente: ahí los tsunamis llegan por GDACS y EMSC.
"""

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

from .normalize import parse_feed, to_event

SOURCE = "tsunamis"
FEEDS = {"PHEB": "https://www.tsunami.gov/events/xml/PHEBAtom.xml",
         "PAAQ": "https://www.tsunami.gov/events/xml/PAAQAtom.xml"}
CENTERS = {"PHEB": "Pacific Tsunami Warning Center (Honolulu)", "PAAQ": "National Tsunami Warning Center (Alaska)"}
SNAPSHOT_TTL_S = 7 * 86400
NOTICE = LicenseNotice(source=SOURCE, license="Dominio público (NOAA/NWS)",
                       text="Boletines: NOAA Tsunami Warning Centers", url="https://www.tsunami.gov/")


class TsunamisPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("boletines", self.poll, "*/10 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/boletines", summary="Último boletín de cada centro de alerta de tsunamis")
        async def bulletins():
            snap = await ctx.store.get_snapshot("tsunamis", "boletines", allow_expired=True)
            if not snap:
                return envelope({"status": "pending", "items": []}, sources=[SOURCE], license_notices=[NOTICE])
            items = snap["data"]["items"]
            return envelope({"status": "ok", "updated_at": snap["data"]["updated_at"], "items": items,
                             "active_threat": any(i["threat"] for i in items)},
                            total_count=len(items), sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], "boletines"))

        ctx.add_router(router)

    async def poll(self) -> None:
        async with self.ctx.ingest(SOURCE, "boletines") as run:
            bulletins, failed = [], []
            for code, url in FEEDS.items():
                resp = await self.ctx.http.get(url)
                run.calls += 1
                if resp.status_code != 200:
                    failed.append(f"{code}: HTTP {resp.status_code}")
                    continue
                bulletins += parse_feed(resp.text, CENTERS[code])
            if not bulletins and failed:
                raise SourceUnavailable(SOURCE, "; ".join(failed))
            events = [e for b in bulletins if (e := to_event(b))]
            result = await self.ctx.store.upsert_events(events) if events else IngestResult()
            result.read = len(bulletins)
            run.add(result)
            items = [{**b, "threat": to_event(b) is not None} for b in bulletins]
            await self.ctx.store.put_snapshot("tsunamis", "boletines", {"updated_at": iso(utcnow()), "items": items},
                                              SNAPSHOT_TTL_S)


def create_plugin() -> Plugin:
    return TsunamisPlugin()

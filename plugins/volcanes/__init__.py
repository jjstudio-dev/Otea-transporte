"""Volcanes con actividad en el informe semanal de Smithsonian GVP y USGS (cada jueves).

El RSS (verificado el 01-11-2026) está en ISO-8859-1 y trae para cada volcán del informe su posición (georss), el
periodo y un resumen del observatorio oficial de su país. No es una lista completa de erupciones, sino la actividad
que cumple los criterios del informe. El semáforo oficial de Canarias (PEVOLCA/IGN) no tiene API abierta: aparece
aquí solo si el informe semanal lo recoge.
"""

from dash_core.sdk import CoreContext, Plugin

from .normalize import parse_report, to_event

SOURCE = "volcanes"
URL = "https://volcano.si.edu/news/WeeklyVolcanoRSS.xml"


class VolcanesPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("informe", self.poll, "40 */6 * * *", run_on_start=True)

    async def poll(self) -> None:
        async with self.ctx.ingest(SOURCE, "informe") as run:
            resp = await self.ctx.http.get(URL)
            run.calls += 1
            resp.raise_for_status()
            reports = parse_report(resp.content)
            result = await self.ctx.store.upsert_events([to_event(v) for v in reports])
            result.read = len(reports)
            run.add(result)


def create_plugin() -> Plugin:
    return VolcanesPlugin()

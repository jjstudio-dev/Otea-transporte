from ..declarative import map_items, render_params
from .base import CoreContext, Plugin


class DeclarativePlugin(Plugin):
    """Plugin construido solo con plugin.yaml (`components`): sin código Python propio."""

    def register(self, ctx: CoreContext) -> None:
        for comp in ctx.manifest.components:
            ctx.add_task(comp["id"], self._make_task(ctx, comp), comp.get("schedule"),
                         run_on_start=bool(comp.get("run_on_start")))

    @staticmethod
    def _make_task(ctx: CoreContext, comp: dict):
        source = comp.get("source", ctx.plugin_id)

        async def task() -> None:
            req = comp["request"]
            async with ctx.ingest(source, comp["id"]) as run:
                params = render_params(req.get("params", {}), ctx.secrets)
                resp = await ctx.http.get(req["url"], params=params or None, headers=req.get("headers"))
                run.calls += 1
                if resp.status_code in comp.get("empty_on_status", []):
                    return  # p. ej. GDACS responde 404 cuando no hay episodios activos
                resp.raise_for_status()
                records, counts = map_items(comp, resp.json(), source)
                run.add(counts)
                if comp["kind"] == "events":
                    stored = await ctx.store.upsert_events(records)
                else:
                    stored = await ctx.store.upsert_series(records)
                run.result.accepted, run.result.duplicates = stored.accepted, stored.duplicates
        return task

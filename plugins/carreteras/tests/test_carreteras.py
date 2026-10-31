from pathlib import Path

from dash_core.testing import make_ctx
from dt_plugins.carreteras import create_plugin
from dt_plugins.carreteras.normalize import events, level, parse, title

PLUGIN_DIR = Path(__file__).parents[1]
XML = (PLUGIN_DIR / "fixtures" / "dgt_datex2_v36_2026-10-21_recorte.xml").read_bytes()


def test_parse_real_recorte():
    inc = parse(XML)
    assert inc and all(i["start"].endswith("Z") and -20 < i["lon"] < 5 and 27 < i["lat"] < 44 for i in inc)
    # las obras que no cortan la carretera se descartan
    assert not any(i["cause"] == "roadMaintenance" and i["kind"] != "roadClosed" for i in inc)
    flood = next(i for i in inc if i["detail"] == "flooding")
    assert flood["natural"] and level(flood) == "orange"
    assert title(flood).startswith(("Inundación", "Carretera cortada"))
    assert {level(i) for i in inc} <= {"orange", "yellow", None}
    evs = events(inc)
    assert evs[0].type == "road_incident" and evs[0].properties["road"]


async def test_ingest_and_nearby(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest()
    rows = await ctx.store.query_events(sources=["carreteras"])
    assert rows
    flood = next(r for r in rows if r["properties"]["detail"] == "flooding")
    loc = await ctx.store.add_location(name="Cerca", lat=flood["lat"] + 0.05, lon=flood["lon"])
    items = await plugin.nearby([loc])
    assert any(i.id == f"event:carreteras:{flood['external_id']}" and i.level == "orange" for i in items)
    await ctx.http.aclose()
    ctx.store.close()

from datetime import timedelta
from pathlib import Path

from dash_core.sdk import SeriesPoint, iso, parse_iso, utcnow
from dash_core.testing import load_fixture, make_ctx
from dt_plugins.apagones import create_plugin
from dt_plugins.apagones.normalize import demand_drop, drop_level, ioda_events, matches, ongoing

PLUGIN_DIR = Path(__file__).parents[1]


def test_demand_drop_levels():
    obs = [{"t": "2026-04-28T10:35:00Z", "v": 12e9}]
    fc = [{"t": "2026-04-28T10:35:00Z", "v": 27e9}]
    d = demand_drop(obs, fc)
    assert d["drop"] == 0.556 and drop_level(d) == "red"
    assert drop_level(demand_drop([{"t": "x", "v": 22e9}], [{"t": "x", "v": 26e9}])) == "orange"
    assert drop_level(demand_drop([{"t": "x", "v": 25e9}], [{"t": "x", "v": 26e9}])) is None
    assert demand_drop([], fc) is None


def test_ioda_real_fixture():
    evs = ioda_events(load_fixture(PLUGIN_DIR, "ioda_events_es_2026-10-21.json"))
    assert len(evs) == 50 and all(e["start"].endswith("Z") and e["end"] >= e["start"] for e in evs)
    last_end = max(parse_iso(e["end"]) for e in evs)
    assert ongoing(evs, last_end + timedelta(minutes=10)) and not ongoing(evs, last_end + timedelta(hours=2))
    assert matches("Valencia", {"name": "Valencia"}) and matches("Madrid", {"name": "Centro", "admin1": "Madrid"})
    assert not matches("Valencia", {"name": "Paterna"}) and not matches(None, {"name": "x"})


async def test_nearby_blackout_from_ree_series(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Valencia", lat=39.47, lon=-0.38)
    t = iso(utcnow().replace(second=0, microsecond=0) - timedelta(minutes=5))
    await ctx.store.upsert_series([SeriesPoint("ree", "ree.demand", t, 12e9, region="es-peninsula", kind="observed"),
                                   SeriesPoint("ree", "ree.demand", t, 27e9, region="es-peninsula", kind="forecast")])
    items = await plugin.nearby([loc])
    assert [i.level for i in items if i.kind == "blackout"] == ["red"]
    await plugin.ingest_ioda()
    assert (await plugin.status())["internet_6h"]
    await ctx.http.aclose()
    ctx.store.close()

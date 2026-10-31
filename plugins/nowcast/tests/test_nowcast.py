from datetime import timedelta
from pathlib import Path

from dash_core.sdk import iso, parse_iso
from dash_core.testing import load_fixture, make_ctx
from dt_plugins.nowcast import create_plugin
from dt_plugins.nowcast.normalize import level, outlook, points

PLUGIN_DIR = Path(__file__).parents[1]
NOW = parse_iso("2026-10-21T21:00:00Z")


def _pts(values):
    return [[iso(NOW + timedelta(minutes=15 * (k + 1))), v] for k, v in enumerate(values)]


def test_real_fixture_dry():
    pts = points(load_fixture(PLUGIN_DIR, "minutely15_valencia_2026-10-21.json"))
    assert len(pts) == 12 and all(t.endswith("Z") for t, _ in pts)
    o = outlook(pts, parse_iso(pts[0][0]) - timedelta(minutes=5))
    assert o["status"] == "ok" and o["starts_in_min"] is None and level(o) is None


def test_outlook_and_levels():
    o = outlook(_pts([0, 0, 0.4, 0.8, 1.0, 0.2, 0, 0, 0, 0, 0, 0]), NOW)
    assert o["starts_in_min"] == 45 and o["mm_1h"] == 1.2 and o["peak_mm_h"] == 4.0 and not o["raining"]
    assert level(o) == "yellow"
    assert level(outlook(_pts([3.0, 4.0] + [0] * 10), NOW)) == "orange"     # 16 mm/h
    assert level(outlook(_pts([9.0] + [0] * 11), NOW)) == "red"             # 36 mm/h
    assert level(outlook(_pts([0] * 6 + [5.0] * 6), NOW)) is None          # empieza dentro de más de una hora
    assert outlook([], NOW) == {"status": "no_data"}


async def test_ingest_view_and_nearby(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Valencia", lat=39.47, lon=-0.38)
    await plugin.ingest()
    v = await plugin.view(loc)
    assert v["status"] in ("ok", "no_data") and len(v["points"]) == 12
    await ctx.store.put_snapshot("nowcast", loc["id"], {"points": _pts([0, 1.0, 2.0] + [0] * 9),
                                                         "fetched_at": iso(NOW)}, 3600)
    (item,) = await plugin.nearby([loc], now=NOW)
    assert item.title == "Lluvia en ~30 min en Valencia" and item.level == "yellow"
    await ctx.http.aclose()
    ctx.store.close()

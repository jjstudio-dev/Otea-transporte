from pathlib import Path

from dash_core.sdk import parse_iso
from dash_core.testing import load_fixture, make_ctx
from dt_plugins.espacio import create_plugin, is_night
from dt_plugins.espacio.normalize import aurora_chance, aurora_grid, launches

PLUGIN_DIR = Path(__file__).parents[1]


def test_launches_from_real_fixture():
    ls = launches(load_fixture(PLUGIN_DIR, "ll2_upcoming_2026-10-21.json"))
    assert len(ls) == 7                                              # el primero ya despegó (Success)
    first = ls[0]
    assert first["name"].startswith("Falcon 9") and first["net"].endswith("Z") and first["lat"] == 34.632


def test_aurora_from_real_fixture():
    grid = aurora_grid(load_fixture(PLUGIN_DIR, "ovation_europa_2026-10-21_recorte.json"))
    assert grid["cells"] and all(-180 <= c[0] < 180 for c in grid["cells"])
    assert aurora_chance(grid["cells"], 39.47, -0.38) < 10           # Valencia: casi nunca
    tromso = aurora_chance(grid["cells"], 69.65, 18.96)
    assert tromso >= aurora_chance(grid["cells"], 39.47, -0.38)
    assert aurora_chance([[0, 60, 50]], 55, 0) == 50 and aurora_chance([[0, 50, 50]], 55, 0) == 0   # solo hacia el polo


def test_is_night():
    assert is_night(40.0, -3.7, parse_iso("2026-06-21T23:30:00Z"))
    assert not is_night(40.0, -3.7, parse_iso("2026-06-21T12:00:00Z"))


async def test_ingest_and_summary(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await ctx.store.add_location(name="Valencia", lat=39.47, lon=-0.38)
    await plugin.ingest_launches()
    await plugin.ingest_aurora()
    s = await plugin.summary()
    assert len(s["launches"]) == 7 and s["aurora"]["locations"][0]["name"] == "Valencia"
    assert all(launch["near"] is None for launch in s["launches"])  # ninguna base a menos de 1500 km de Valencia
    await ctx.http.aclose()
    ctx.store.close()

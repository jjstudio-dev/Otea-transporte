from pathlib import Path

from dash_core.testing import load_fixture, make_ctx
from dt_plugins.swpc_scales import create_plugin, series_points

PLUGIN_DIR = Path(__file__).parents[1]


def test_scales_now_yesterday_and_forecast():
    points = series_points(load_fixture(PLUGIN_DIR, "noaa-scales_2026-10-21.json"))
    by = {(p.series_key, p.kind, p.at): p.value for p in points}
    assert by[("swpc.scale_g", "observed", "2026-10-21T01:32:00Z")] == 0
    assert by[("swpc.scale_r", "observed", "2026-10-20T01:32:00Z")] == 0           # "-1": ayer
    assert by[("swpc.scale_g", "forecast", "2026-10-21T00:00:00Z")] == 1           # G1 prevista hoy
    assert by[("swpc.prob_r1", "forecast", "2026-10-21T00:00:00Z")] == 0.25
    assert by[("swpc.prob_r3", "forecast", "2026-10-23T00:00:00Z")] == 0.05
    assert by[("swpc.prob_s1", "forecast", "2026-10-22T00:00:00Z")] == 0.05
    # en la previsión no hay escala S ni R, solo probabilidades
    assert ("swpc.scale_s", "forecast", "2026-10-22T00:00:00Z") not in by
    assert all(p.unit == "1" and p.source == "swpc-scales" for p in points)


def test_tolerates_missing_and_odd_values():
    assert series_points({"0": {"DateStamp": "2026-10-21", "G": {"Scale": "x"}}, "meta": {}, "1": {}}) == []


async def test_poll_ingests_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    keys = {s["series_key"] for s in await ctx.store.list_series()}
    assert keys == {"swpc.scale_g", "swpc.scale_s", "swpc.scale_r", "swpc.prob_s1", "swpc.prob_r1", "swpc.prob_r3"}
    await ctx.http.aclose()
    ctx.store.close()

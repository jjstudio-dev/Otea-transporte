from pathlib import Path

import pytest

from dash_core.testing import load_fixture, make_ctx
from dt_plugins.rainviewer import create_plugin, frames

PLUGIN_DIR = Path(__file__).parents[1]


def test_frames_from_real_index():
    out = frames(load_fixture(PLUGIN_DIR, "weather-maps_2026-10-21.json"))
    assert len(out) == 13 and [f.time for f in out] == sorted(f.time for f in out)
    assert out[0].id == "c342493fd34a" and out[0].time == "2026-10-20T22:50:00Z"
    assert out[0].url == "https://tilecache.rainviewer.com/v2/radar/c342493fd34a/256/{z}/{x}/{y}/2/1_1.png"


def test_unexpected_host_is_rejected():
    with pytest.raises(ValueError, match="host inesperado"):
        frames({"host": "https://evil.example", "radar": {"past": [{"time": 0, "path": "/v2/radar/x"}]}})


async def test_layer_and_frames_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    create_plugin().register(ctx)
    [layer] = ctx.layers
    assert layer.time == "frames" and layer.max_zoom == 7 and layer.plugin_id == "rainviewer"
    got = await ctx.frame_resolvers[layer.id]()
    assert len(got) == 13
    await ctx.http.aclose()
    ctx.store.close()

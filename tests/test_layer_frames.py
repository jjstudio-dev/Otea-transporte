"""Capas por fotogramas: lista, ?frame= validado contra ella, caché por fotograma y sin red."""

import pytest
from fastapi.testclient import TestClient

from dash_core.layers import FrameIndex, LayerFrame, LayerSpec, time_steps

EUMET = LayerSpec(id="x.sat", title="t", group="clouds", kind="wms", url="https://h/wms", attribution="a",
                  time="datetime", time_step_s=600, time_lag_s=1200)


def test_time_steps_end_at_default_time():
    steps = time_steps(EUMET, 1_792_540_000)
    assert len(steps) == 18 and steps[-1].id == "2026-10-20T23:20:00Z" and steps[0].id == "2026-10-20T20:30:00Z"
    daily = LayerSpec(id="x.day", title="t", group="sat", kind="xyz", url="https://h/{time}/{z}/{x}/{y}",
                      attribution="a", time="date", time_lag_s=86400)
    assert [s.id for s in time_steps(daily, 1_792_540_000)][-1] == "2026-10-19"


def test_frames_layer_validation():
    with pytest.raises(ValueError):
        LayerSpec(id="x.a", title="t", group="g", kind="xyz", attribution="a")           # sin url
    with pytest.raises(ValueError):
        LayerSpec(id="x.a", title="t", group="g", kind="wms", attribution="a", time="frames")
    with pytest.raises(ValueError):
        LayerFrame(id="a", time="2026-10-20T00:00:00Z", url="https://h/tile.png")       # sin {z}{x}{y}
    with pytest.raises(ValueError):
        LayerFrame(id="../x", time="2026-10-20T00:00:00Z")


async def test_frame_index_caches_and_survives_failures():
    layer = LayerSpec(id="x.f", title="t", group="g", kind="xyz", attribution="a", time="frames", frames_ttl_s=60)
    calls = []

    async def resolver():
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("sin red")
        return [{"id": "b", "time": "2026-10-20T00:10:00Z", "url": "https://h/b/{z}/{x}/{y}.png"},
                {"id": "a", "time": "2026-10-20T00:00:00Z", "url": "https://h/a/{z}/{x}/{y}.png"}]

    index = FrameIndex()
    assert [f.id for f in await index.frames(layer, resolver, 1000)] == ["a", "b"]
    assert len(await index.frames(layer, resolver, 1030)) == 2 and len(calls) == 1      # dentro del TTL
    assert len(await index.frames(layer, resolver, 2000)) == 2 and len(calls) == 2      # falla: la última lista
    with pytest.raises(RuntimeError):
        await FrameIndex().frames(layer, resolver, 0)


def test_frames_route_and_tile_proxy(full_app):
    with TestClient(full_app) as client:
        layers = {layer["id"]: layer for layer in client.get("/v1/layers").json()["data"]}
        radar = layers["rainviewer.radar"]
        assert radar["time"] == "frames" and radar["default_time"] is None
        assert radar["frames_url"] == "/v1/layers/rainviewer.radar/frames"
        body = client.get(radar["frames_url"]).json()
        assert body["meta"]["param"] == "frame" and len(body["data"]) == 13
        assert set(body["data"][0]) == {"id", "time"}                                   # sin la URL de origen
        first = body["data"][0]["id"]

        t1 = client.get("/v1/tiles/rainviewer.radar/3/3/3", params={"frame": first})
        t2 = client.get("/v1/tiles/rainviewer.radar/3/3/3", params={"frame": first})
        assert t1.status_code == 200 and (t1.headers["x-cache"], t2.headers["x-cache"]) == ("MISS", "HIT")
        assert client.get("/v1/tiles/rainviewer.radar/3/3/3").status_code == 200        # el último fotograma
        assert client.get("/v1/tiles/rainviewer.radar/3/3/3", params={"frame": "ffffffffffff"}).status_code == 404
        assert client.get("/v1/tiles/rainviewer.radar/3/3/3", params={"frame": "../x"}).status_code == 400
        assert client.get("/v1/tiles/rainviewer.radar/8/0/0").status_code == 204         # por encima del zoom 7

        steps = client.get("/v1/layers/eumetview.geocolour/frames").json()
        assert steps["meta"]["param"] == "time" and steps["data"][-1]["id"] == layers["eumetview.geocolour"][
            "default_time"]
        assert client.get("/v1/layers/nope/frames").status_code == 404
    assert not full_app.state.replay.unmatched

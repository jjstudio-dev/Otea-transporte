"""Proxy de teselas: descargas simultáneas unidas, margen de tiempo y caché larga con hora fija."""

import asyncio
from types import SimpleNamespace

import httpx

from dash_api.routes.layers import TILE_TIMEOUT, YEAR_S, _download, _serve
from dash_core.layers import LayerSpec

LAYER = LayerSpec(id="x.sat", title="t", group="clouds", kind="xyz", url="https://h/{z}/{x}/{y}.png", attribution="a",
                  ttl_s=YEAR_S)


class FakeHttp:
    def __init__(self, status=200, ctype="image/png", body=b"\x89PNG-tile"):
        self.calls, self.timeouts, self.status, self.ctype, self.body = 0, [], status, ctype, body

    async def request(self, method, url, **kwargs):
        self.calls += 1
        self.timeouts.append(kwargs.get("timeout"))
        await asyncio.sleep(0.05)                      # tiempo para que las demás peticiones lleguen
        return httpx.Response(self.status, headers={"content-type": self.ctype}, content=self.body,
                              request=httpx.Request(method, url))


def _req():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


async def test_simultaneous_requests_share_one_download(tmp_path):
    ctx, req, path = SimpleNamespace(http=FakeHttp()), _req(), tmp_path / "3" / "1" / "2.tile"
    results = await asyncio.gather(*[_download(req, ctx, path, "https://h/3/1/2.png") for _ in range(6)])
    assert results == [True] * 6 and ctx.http.calls == 1
    assert path.read_bytes() == b"\x89PNG-tile" and path.with_suffix(".ctype").read_text() == "image/png"
    assert req.app.state.tile_flights == {}            # sin descargas pendientes al terminar
    assert ctx.http.timeouts == [TILE_TIMEOUT] and TILE_TIMEOUT.read >= 30


async def test_upstream_404_is_no_tile_and_errors_are_not_cached(tmp_path):
    req, path = _req(), tmp_path / "a.tile"
    assert await _download(req, SimpleNamespace(http=FakeHttp(status=404)), path, "https://h/x") is None
    assert not path.exists()
    for http in (FakeHttp(status=502), FakeHttp(ctype="text/html")):
        try:
            await _download(req, SimpleNamespace(http=http), path, "https://h/x")
        except (httpx.HTTPStatusError, ValueError):
            pass
        else:
            raise AssertionError("debía fallar")
        assert not path.exists() and req.app.state.tile_flights == {}


async def test_cache_control_is_long_only_with_a_pinned_time(tmp_path):
    path = tmp_path / "t.tile"
    path.write_bytes(b"x")
    pinned = await _serve(path, LAYER, cached=True, pinned=True)
    default = await _serve(path, LAYER, cached=True)
    daily = LayerSpec(id="x.d", title="t", group="g", kind="xyz", url="https://h/{z}/{x}/{y}", attribution="a",
                      ttl_s=86400)
    assert pinned.headers["cache-control"] == f"public, max-age={YEAR_S}"
    assert default.headers["cache-control"] == "public, max-age=86400"
    assert (await _serve(path, daily, cached=True, pinned=True)).headers["cache-control"] == "public, max-age=86400"

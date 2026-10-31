import httpx
import pytest

from dash_core.errors import HostNotAllowed, ResponseTooLarge
from dash_core.http import SafeHttpClient


def client(handler, **kw) -> SafeHttpClient:
    return SafeHttpClient(["api.example.org"], "DashTiempo/test", transport=httpx.MockTransport(handler), **kw)


async def test_allowed_host_and_user_agent():
    seen = {}

    def handler(req):
        seen["ua"] = req.headers["user-agent"]
        return httpx.Response(200, json={"ok": True})

    c = client(handler)
    r = await c.get("https://api.example.org/x", params={"a": 1})
    assert r.json() == {"ok": True}
    assert seen["ua"] == "DashTiempo/test"


@pytest.mark.parametrize("url", [
    "https://evil.example.com/x",
    "https://api.example.org.evil.com/x",
    "http://api.example.org/x",
    "file:///etc/passwd",
    "https://169.254.169.254/latest/meta-data",
])
async def test_blocks_disallowed_urls(url):
    c = client(lambda req: httpx.Response(200))
    with pytest.raises(HostNotAllowed):
        await c.get(url)


async def test_plain_http_allowed_for_local_plugins():
    c = SafeHttpClient(["readsb"], "ua", allow_plain_http=True,
                       transport=httpx.MockTransport(lambda req: httpx.Response(200, text="ok")))
    assert (await c.get("http://readsb/data/aircraft.json")).text == "ok"


async def test_plain_http_only_for_declared_hosts():
    """ http solo hacia los hosts de plain_http_hosts, también en las redirecciones; el resto exige https."""
    def handler(req):
        if req.url.path == "/img":
            return httpx.Response(302, headers={"location": "http://pub.example.es/real"})
        return httpx.Response(200, text=f"{req.url.scheme}:{req.url.host}{req.url.path}")

    c = SafeHttpClient(["pub.example.es", "api.example.org"], "ua", plain_http_hosts=["pub.example.es"],
                       transport=httpx.MockTransport(handler))
    assert (await c.get("http://pub.example.es/img")).text == "http:pub.example.es/real"
    assert (await c.get("https://pub.example.es/x")).text == "https:pub.example.es/x"
    with pytest.raises(HostNotAllowed):
        await c.get("http://api.example.org/x")


async def test_redirect_to_disallowed_host_is_blocked():
    def handler(req):
        if req.url.host == "api.example.org":
            return httpx.Response(302, headers={"location": "https://evil.example.com/steal"})
        return httpx.Response(200)

    with pytest.raises(HostNotAllowed):
        await client(handler).get("https://api.example.org/x")


async def test_redirect_within_allowed_host_is_followed():
    def handler(req):
        if req.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return httpx.Response(200, text=req.url.path)

    assert (await client(handler).get("https://api.example.org/old")).text == "/new"


async def test_response_size_limit():
    c = client(lambda req: httpx.Response(200, content=b"x" * 2048), max_bytes=1024)
    with pytest.raises(ResponseTooLarge):
        await c.get("https://api.example.org/big")


async def test_get_retries_once_when_it_cannot_connect(monkeypatch):
    monkeypatch.setattr("dash_core.http.CONNECT_RETRY_DELAY_S", 0)
    calls = []

    def flaky(req):
        calls.append(req.method)
        if len(calls) == 1:
            raise httpx.ConnectTimeout("lento", request=req)
        return httpx.Response(200, json={"ok": True})

    assert (await client(flaky).get("https://api.example.org/x")).json() == {"ok": True} and calls == ["GET", "GET"]

    def down(req):
        calls.append(req.method)
        raise httpx.ConnectError("caído", request=req)

    calls.clear()
    with pytest.raises(httpx.ConnectError):
        await client(down).get("https://api.example.org/x")
    assert len(calls) == 2                                       # un solo reintento
    calls.clear()
    with pytest.raises(httpx.ConnectError):
        await client(down).request("POST", "https://api.example.org/x", json={})
    assert calls == ["POST"]                                     # un POST no se repite

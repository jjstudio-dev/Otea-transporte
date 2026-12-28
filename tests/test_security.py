"""Seguridad y acceso (E2: ). Criterios de salida de la etapa."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from dash_api.security import authenticate, set_owner_password
from dash_core.auth import (
    TokenBucketLimiter,
    grants,
    hash_password,
    is_loopback,
    sign_session,
    valid_scope,
    verify_password,
    verify_session,
)
from dash_core.errors import ApiError
from dash_core.testing import make_app, make_registry

PASSWORD = "contraseña-de-prueba"


# ------------------------------------------------------------------ piezas puras
def test_scope_rules():
    assert grants({"admin"}, "read:weather") and grants({"read:*"}, "read:tracks")
    assert grants({"ingest:*"}, "ingest:position") and grants(set(), None)
    assert not grants({"read:weather"}, "read:events") and not grants({"read:*"}, "export")
    assert not grants({"read:*"}, "admin")
    assert valid_scope("ingest:position") and valid_scope("read:status") and not valid_scope("read:todo")


def test_password_and_session_signing():
    h = hash_password(PASSWORD)
    assert h.startswith("$argon2id$") and verify_password(h, PASSWORD) and not verify_password(h, "otra-cosa-x")
    with pytest.raises(ValueError):
        hash_password("corta")
    secret = b"s" * 32
    cookie = sign_session({"exp": 2_000_000_000, "pwd": "a"}, secret)
    assert verify_session(cookie, secret, now=1_000_000_000) == {"exp": 2_000_000_000, "pwd": "a"}
    assert verify_session(cookie, b"t" * 32, now=1) is None                 # otra clave
    assert verify_session(cookie, secret, now=3_000_000_000) is None        # caducada
    assert verify_session(cookie[:-2] + "xx", secret, now=1) is None        # manipulada
    assert verify_session("basura", secret) is None


def test_token_bucket():
    t = [0.0]
    rl = TokenBucketLimiter(clock=lambda: t[0])
    assert [rl.hit("k", 3) for _ in range(3)] == [0, 0, 0]
    assert rl.hit("k", 3) == pytest.approx(20.0)        # 3/min -> una ficha cada 20 s
    t[0] = 20.0
    assert rl.hit("k", 3) == 0 and rl.hit("otra", 3) == 0


def test_loopback_detection():
    assert all(is_loopback(h) for h in ("127.0.0.1", "::1", "[::1]", "localhost", "127.8.9.1"))
    assert not any(is_loopback(h) for h in ("0.0.0.0", "192.168.1.10", "100.64.0.1", "", None))


# ------------------------------------------------------------------ arranque seguro
def test_refuses_to_start_without_auth_outside_loopback(make_settings):
    with pytest.raises(RuntimeError, match="DT_AUTH=off"):
        make_app(make_settings(bind="0.0.0.0", auth="off"))
    assert make_settings(bind="0.0.0.0").auth_enabled              # auto fuera de loopback -> obligatoria
    assert not make_settings(bind="127.0.0.1").auth_enabled        # auto en loopback -> dev sin login


def test_auth_off_rejects_non_loopback_socket(make_settings):
    app = make_app(make_settings(auth="off"))
    scope = {"type": "http", "method": "GET", "path": "/v1/plugins", "headers": [], "query_string": b"",
             "server": ("192.168.1.20", 8000), "client": ("192.168.1.30", 5000), "app": app}
    with pytest.raises(ApiError) as exc:
        asyncio.run(authenticate(Request(scope)))
    assert exc.value.status == 403
    scope["server"] = ("127.0.0.1", 8000)
    assert asyncio.run(authenticate(Request(scope))).kind == "local"
    app.state.store.close()


# ------------------------------------------------------------------ keys, scopes y sesión
@pytest.fixture
def secured(make_settings):
    """App con autenticación obligatoria, una key de admin y otra de solo lectura de tiempo."""
    settings = make_settings(auth="on", rate_limit_per_min=0)
    app = make_app(settings, make_registry(settings))
    with TestClient(app) as client:
        store = app.state.store
        client.portal.call(set_owner_password, store, PASSWORD)
        login = client.post("/v1/auth/login", json={"password": PASSWORD})
        assert login.status_code == 200 and "dt_session" in login.cookies
        made = client.post("/v1/admin/apikeys", json={"name": "admin", "scopes": ["admin"]}).json()["data"]
        weather = client.post("/v1/admin/apikeys", json={"name": "movil", "scopes": ["read:weather"]}).json()
        assert weather["meta"]["warnings"]
        client.post("/v1/auth/logout")
        client.cookies.clear()
        yield client, app, {"admin": made["token"], "weather": weather["data"]["token"],
                            "weather_id": weather["data"]["id"]}


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def test_without_credentials_everything_but_health_is_401(secured):
    client, app, _ = secured
    assert client.get("/v1/health").status_code == 200
    assert client.get("/v1/auth/status").json()["data"] == {"auth_enabled": True, "owner_configured": True,
                                                              "authenticated": False, "setup_open": False}
    paths = [p for p in app.openapi()["paths"] if "{" not in p and not p.startswith(("/v1/health", "/v1/auth/"))]
    assert len(paths) > 15
    for path in paths:
        r = client.get(path)
        assert r.status_code in (401, 405), path
        if r.status_code == 401:
            assert r.json()["error"]["code"] == "UNAUTHENTICATED" and r.headers["www-authenticate"] == "Bearer"


def test_scopes_are_enforced(secured):
    client, _, keys = secured
    # admin puede escribir (aquí: 409 porque el planificador está apagado en tests, no 401/403)
    assert client.post("/v1/admin/tasks/x/run", headers=_h(keys["admin"])).status_code == 409
    w = _h(keys["weather"])
    assert client.get("/v1/locations", headers=w).status_code == 200
    assert client.get("/v1/x/open-meteo/current", params={"lat": 40.4, "lon": -3.7}, headers=w).status_code == 200
    denied = client.get("/v1/events", headers=w)
    assert denied.status_code == 403 and denied.json()["error"]["details"]["required"] == "read:events"
    assert client.get("/v1/x/celestrak/gp", headers=w).status_code == 403          # route_scope read:tracks
    assert client.post("/v1/locations", json={"name": "Y", "lat": 1, "lon": 1}, headers=w).status_code == 403
    assert client.get("/v1/admin/apikeys", headers=w).status_code == 403
    assert client.get("/v1/plugins", headers=_h("dt_inventada")).status_code == 401
    via_header = client.get("/v1/locations", headers={"X-API-Key": keys["weather"]})
    assert via_header.status_code == 200


def test_key_listing_hides_tokens_and_revocation_works(secured):
    client, _, keys = secured
    listed = client.get("/v1/admin/apikeys", headers=_h(keys["admin"])).json()["data"]
    assert {k["name"] for k in listed} == {"admin", "movil"}
    assert all("token" not in k and "token_hash" not in k for k in listed)
    bad = client.post("/v1/admin/apikeys", json={"name": "x", "scopes": ["root"]}, headers=_h(keys["admin"]))
    assert bad.status_code == 400
    assert client.delete(f"/v1/admin/apikeys/{keys['weather_id']}", headers=_h(keys["admin"])).status_code == 200
    assert client.get("/v1/locations", headers=_h(keys["weather"])).status_code == 401


def test_rate_limit_per_key(make_settings):
    settings = make_settings(auth="on", rate_limit_per_min=3)
    app = make_app(settings)
    with TestClient(app) as client:
        from dash_core.auth import hash_token
        client.portal.call(lambda: app.state.store.add_api_key(name="r", token_hash=hash_token("dt_x"),
                                                               scopes=["read:status"]))
        codes = [client.get("/v1/plugins", headers=_h("dt_x")).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        r = client.get("/v1/plugins", headers=_h("dt_x"))
        assert r.json()["error"]["code"] == "RATE_LIMITED" and int(r.headers["retry-after"]) >= 1


def test_owner_session_and_password_change(make_settings):
    app = make_app(make_settings(auth="on"))
    with TestClient(app) as client:
        assert client.post("/v1/auth/login", json={"password": PASSWORD}).json()["error"]["code"] == "NO_OWNER"
        client.portal.call(set_owner_password, app.state.store, PASSWORD)
        assert client.post("/v1/auth/login", json={"password": "mala-contraseña"}).status_code == 401
        ok = client.post("/v1/auth/login", json={"password": PASSWORD})
        cookie = ok.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert client.get("/v1/sources").status_code == 200
        assert client.get("/v1/auth/status").json()["data"]["authenticated"] is True
        client.portal.call(set_owner_password, app.state.store, PASSWORD + "-nueva")
        assert client.get("/v1/sources").status_code == 401               # sesiones anteriores invalidadas


def test_first_password_is_created_once_from_the_web(make_settings):
    app = make_app(make_settings(auth="on"))
    with TestClient(app) as client:
        assert client.get("/v1/auth/status").json()["data"]["setup_open"] is True
        assert client.post("/v1/auth/setup", json={"password": "corta"}).status_code in (400, 422)
        assert client.post("/v1/auth/setup", json={"password": PASSWORD}).status_code == 200
        assert client.get("/v1/sources").status_code == 200                 # queda dentro
        assert client.get("/v1/auth/status").json()["data"]["setup_open"] is False
        again = client.post("/v1/auth/setup", json={"password": PASSWORD + "-otra"})
        assert again.json()["error"]["code"] == "OWNER_EXISTS"
        assert client.post("/v1/auth/login", json={"password": PASSWORD}).status_code == 200


def test_first_password_window_closes(make_settings):
    app = make_app(make_settings(auth="on", setup_window_min=0))
    with TestClient(app) as client:
        assert client.get("/v1/auth/status").json()["data"]["setup_open"] is False
        assert client.post("/v1/auth/setup", json={"password": PASSWORD}).json()["error"]["code"] == "SETUP_CLOSED"
        assert client.post("/v1/auth/login", json={"password": PASSWORD}).json()["error"]["code"] == "NO_OWNER"


def test_initial_password_from_settings_never_overwrites(make_settings):
    with TestClient(make_app(make_settings(auth="on", password=PASSWORD))) as client:
        assert client.post("/v1/auth/login", json={"password": PASSWORD}).status_code == 200
    with TestClient(make_app(make_settings(auth="on", password=PASSWORD + "-otra"))) as client:
        assert client.post("/v1/auth/login", json={"password": PASSWORD}).status_code == 200


def test_login_is_rate_limited(make_settings):
    app = make_app(make_settings(auth="on"))
    with TestClient(app) as client:
        client.portal.call(set_owner_password, app.state.store, PASSWORD)
        codes = [client.post("/v1/auth/login", json={"password": "x"}).status_code for _ in range(11)]
        assert codes[:10] == [401] * 10 and codes[10] == 429


def test_security_headers_and_cors(make_settings):
    app = make_app(make_settings(cors_origins=["http://192.168.1.50:3000"]))
    with TestClient(app) as client:
        r = client.get("/v1/health")
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
        pre = client.options("/v1/plugins", headers={"Origin": "http://192.168.1.50:3000",
                                                     "Access-Control-Request-Method": "GET",
                                                     "Access-Control-Request-Headers": "authorization"})
        assert pre.headers["access-control-allow-origin"] == "http://192.168.1.50:3000"
        other = client.get("/v1/health", headers={"Origin": "http://malo.example"})
        assert "access-control-allow-origin" not in other.headers

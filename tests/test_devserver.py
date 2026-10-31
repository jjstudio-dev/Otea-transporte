"""Servidor de desarrollo: prefijo único /v1; el alias /api/v1 ya no existe."""

from fastapi.testclient import TestClient

from dash_api.devserver import DevServer, web_app
from dash_core.testing import make_app


def test_v1_prefix_and_web(make_settings):
    server = DevServer(make_app(make_settings()), web_app())
    with TestClient(server) as client:
        r = client.get("/v1/health")
        assert r.status_code == 200 and r.json()["data"]["status"] == "ok"
        assert "deprecation" not in r.headers

        assert client.get("/api/v1/health").status_code == 404    # alias retirado en la v0.10.0

        layers = client.get("/v1/layers").json()["data"]
        assert layers and all(layer["tiles"].startswith("/v1/tiles/") for layer in layers if layer.get("tiles"))

        home = client.get("/")
        assert home.status_code == 200 and "text/html" in home.headers["content-type"]
        csp = home.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "cdn.jsdelivr" not in csp and "frame-ancestors 'none'" in csp
        assert client.get("/vendor/cesium-1.120.0/Cesium.js").status_code == 200
        web = client.get("/v1/plugins/adsb-lol/web/index.js")
        assert web.status_code == 200 and web.headers["content-type"].startswith("text/javascript")
        assert client.get("/v1/plugins/adsb-lol/web/../__init__.py").status_code == 404
        assert client.get("/v1/plugins/adsb-lol/web/%2e%2e/__init__.py").status_code == 404
        assert client.get("/v1/plugins/usgs-eq/web/index.js").status_code == 404     # sin parte web
        entries = {p["id"]: p["web_entry"] for p in client.get("/v1/plugins").json()["data"]}
        assert entries["adsb-lol"] == "/v1/plugins/adsb-lol/web/index.js" and entries["usgs-eq"] is None
        assert client.get("/js/api.js").status_code == 200
        assert client.get("/api/otra-cosa").status_code == 404
        assert client.get("/openapi.json").json()["info"]["title"] == "Otea API"

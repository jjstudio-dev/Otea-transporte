"""Empaquetado y criterios de v1.0 que no necesitan Docker (E7)."""

import tomllib

import httpx
from fastapi.testclient import TestClient

from conftest import ROOT
from dash_core.paths import synced_folder
from dash_core.plugins import PluginRegistry
from dash_core.testing import make_app


def test_every_python_package_is_in_the_wheel():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    declared = set(cfg["packages"])
    for name, src in cfg["package-dir"].items():
        base = ROOT / src
        for init in base.rglob("__init__.py"):
            rel = init.parent.relative_to(base)
            if name in ("dash_tiempo_plugins",):   # los plugins viajan como datos, no como paquetes
                continue
            dotted = ".".join([name, *rel.parts]) if rel.parts else name
            assert dotted in declared, f"falta {dotted} en [tool.setuptools].packages"


def test_heavy_backends_are_optional_extras():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    base = " ".join(project["dependencies"])
    assert not any(dep in base for dep in ("psycopg", "redis", "arq"))
    assert {"postgres", "redis", "dev", "ui"} <= set(project["optional-dependencies"])
    assert project["scripts"]["otea"] == project["scripts"]["dash-tiempo"] == "dash_api.cli:main"


def test_synced_folder_detection():
    assert synced_folder("F:/SynologyDrive/proyectos/app/data") == "synologydrive"
    assert synced_folder("C:/Users/x/OneDrive - Empresa/data") == "onedrive"
    assert synced_folder("C:/Users/x/AppData/Local/DashTiempo/data") is None


def test_network_cut_everything_stale_never_500(make_settings, monkeypatch):
    """Criterio v1.0: sin red, las fuentes fallan de forma controlada y la API nunca responde 500."""
    monkeypatch.setattr("dash_core.http.CONNECT_RETRY_DELAY_S", 0)    # el reintento de conexión, sin esperar
    def offline(request):
        raise httpx.ConnectError("sin red", request=request)

    settings = make_settings()
    registry = PluginRegistry(settings, http_transport=httpx.MockTransport(offline)).discover()
    app = make_app(settings, registry)
    with TestClient(app, raise_server_exceptions=False) as client:
        for task in registry.tasks():
            try:
                client.portal.call(task.fn)
            except Exception:  # noqa: BLE001 - la tarea falla (sin red): lo que importa es la API
                pass
        paths = [p for p, item in app.openapi()["paths"].items() if "get" in item and "{" not in p]
        codes = {}
        for path in paths:
            params = {"q": "Valencia"} if path.endswith("/geocode") else {}
            if path.endswith(("/current",)) and "open-meteo" in path:
                params = {"lat": 40.4, "lon": -3.7}
            codes[path] = client.get(path, params=params).status_code
        assert not [p for p, c in codes.items() if c >= 500 and c != 503], codes
        assert codes["/v1/x/open-meteo/current"] == 503          # SOURCE_UNAVAILABLE, no 500
        meta = client.get("/v1/events").json()["meta"]
        runs = client.get("/v1/sources").json()["data"]["summary"]
        assert runs and all(r["last_status"] == "failed" for r in runs)
        assert all(f["status"] == "unknown" for f in meta["freshness"].values())
        assert client.get("/v1/ready").json()["data"]["ready"] is True

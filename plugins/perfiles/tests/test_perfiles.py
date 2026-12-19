from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dash_core.sdk import ApiError
from dash_core.testing import make_ctx
from dt_plugins.perfiles import create_plugin, load_profiles

PLUGIN_DIR = Path(__file__).parents[1]
PLUGINS = PLUGIN_DIR.parent
DATA = load_profiles()
INSTALLED = {yaml.safe_load(f.read_text(encoding="utf-8"))["id"] for f in PLUGINS.glob("*/plugin.yaml")}
CORE_OVERLAYS = {"locations", "quakes", "events", "regions"}      # superposiciones del core: no son de un plugin
PLUGIN_LAYERS = ("base.", "rainviewer.", "eumetview.", "gibs.", "terrain.", "inundables.", "incendios.")


def test_profiles_cover_the_requested_uses():
    ids = [p["id"] for p in DATA["perfiles"]]
    assert ids == ["stock", "tiempo", "mapa-real", "movilidad", "mar", "radio", "sismos"]
    assert DATA["default"] == "stock"
    assert len({p["id"] for p in DATA["perfiles"]}) == len(DATA["perfiles"])


def test_profiles_only_select_layers_never_addons():
    for p in DATA["perfiles"]:
        assert set(p) == {"id", "nombre", "descripcion", "ly", "ov", "solo_local"}
        assert p["ly"] or p["ov"], p["id"]
        assert set(p["solo_local"]) <= set(p["ov"])


def test_overlays_belong_to_an_existing_plugin():
    for p in DATA["perfiles"]:
        for o in p["ov"]:
            if o in CORE_OVERLAYS or o in p["solo_local"]:
                continue
            assert o.split(".")[0] in INSTALLED, f"{p['id']}: «{o}» no es de ningún plugin instalado"
        for ly in p["ly"]:
            assert ly.startswith(PLUGIN_LAYERS), f"{p['id']}: capa «{ly}» desconocida"


@pytest.fixture
def client(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    app = FastAPI()
    app.include_router(ctx.routers[0])
    yield TestClient(app)
    ctx.store.close()


def test_list_and_detail(client):
    body = client.get("/lista").json()
    assert body["data"]["default"] == "stock" and len(body["data"]["perfiles"]) == 7
    mar = client.get("/mar").json()["data"]
    assert "mar.oleaje" in mar["ov"] and "trenes.trains" not in mar["ov"]
    with pytest.raises(ApiError):                                  # la app real lo traduce a 404
        client.get("/no-existe")

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dash_core.testing import make_ctx
from dt_plugins.cams import create_plugin

PLUGIN_DIR = Path(__file__).parents[1]


async def test_status_says_prepared_without_downloads(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    create_plugin().register(ctx)
    app = FastAPI()
    for router in ctx.routers:
        app.include_router(router)
    with TestClient(app) as client:
        d = client.get("/estado").json()["data"]
    assert d["status"] == "prepared" and d["downloads"] is False and "ads_api_key" in d["needs"]
    assert ctx.tasks == [] if hasattr(ctx, "tasks") else True
    ctx.store.close()

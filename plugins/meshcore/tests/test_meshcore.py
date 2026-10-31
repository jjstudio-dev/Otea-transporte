import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

import dt_plugins.meshcore as mod
from dash_core.testing import make_ctx
from dt_plugins.meshcore.normalize import INFRA, Spain, node_row, public_view, spanish_nodes

PLUGIN_DIR = Path(__file__).parents[1]
FEED = json.loads((PLUGIN_DIR / "fixtures" / "meshcore_nodes_2026-10-29.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 10, 29, 16, 0, tzinfo=UTC)


def test_spain_outline_keeps_islands_and_drops_neighbours():
    spain = Spain.load()
    assert spain.contains(39.47, -0.376)            # Valencia
    assert spain.contains(40.42, -3.70)             # Madrid
    assert spain.contains(28.12, -15.43)            # Las Palmas
    assert spain.contains(39.57, 2.65)              # Palma
    assert spain.contains(35.89, -5.32)             # Ceuta
    assert not spain.contains(38.72, -9.14)         # Lisboa
    assert not spain.contains(43.60, 1.44)          # Toulouse
    assert not spain.contains(33.57, -7.59)         # Casablanca
    assert not spain.contains(52.59, -1.14)         # Leicester


def test_node_row_normalizes_and_rejects_unplaced():
    row = node_row(FEED[0])
    assert row["id"] == FEED[0]["public_key"][:12] and row["kind"] == "repeater"
    assert set(row["radio"]) == {"freq_mhz", "sf", "bw_khz", "cr"}
    assert node_row({"public_key": "aa", "adv_lat": 0, "adv_lon": 0}) is None
    assert node_row({"public_key": "aa", "adv_lat": None, "adv_lon": 3}) is None
    assert node_row({"adv_lat": 40, "adv_lon": -3}) is None


def test_spanish_nodes_filters_country_and_age():
    spain = Spain.load()
    everything = spanish_nodes(FEED, spain, NOW, 0)
    assert 20 <= len(everything) < len(FEED)
    assert all(spain.contains(n["lat"], n["lon"]) for n in everything)
    assert not any(n["name"] == "sin posición" for n in everything)
    recent = spanish_nodes(FEED, spain, NOW, 90)
    assert 0 < len(recent) < len(everything)
    assert all(n["last_advert"] >= "2026-07-31" for n in recent)
    assert len({n["id"] for n in everything}) == len(everything)


def test_limited_view_hides_key_and_radio_and_keeps_only_fixed_nodes():
    row = node_row(FEED[0])
    full = public_view(row, limited=False)
    assert full["public_key"] == row["public_key"] and full["radio"]["freq_mhz"] == row["radio"]["freq_mhz"]
    lim = public_view(row, limited=True)
    assert set(lim) == {"id", "name", "kind", "lat", "lon", "last_advert"}
    assert lim["id"] != row["id"] and row["public_key"][:6] not in json.dumps(lim)
    assert INFRA == {"repeater", "room", "sensor"}


async def test_poll_stores_spanish_nodes(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = mod.create_plugin()
    plugin.register(ctx)
    assert ctx.http.max_bytes >= 100 * 1024 * 1024        # el listado real pesa 54 MB
    await plugin.poll(NOW)
    state = await plugin._state()
    assert state["fetched_at"] == "2026-10-29T16:00:00Z" and 20 <= len(state["nodes"]) < len(FEED)
    assert {n["kind"] for n in state["nodes"]} >= {"repeater", "client", "room"}
    await ctx.http.aclose()
    ctx.store.close()


async def test_route_full_edition_then_limited_edition(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = mod.create_plugin()
    plugin.register(ctx)
    await plugin.poll(NOW)
    app = FastAPI()
    app.include_router(ctx.routers[0])
    with TestClient(app) as client:
        full = client.get("/nodos").json()
        assert full["meta"]["edition"] == "full" and full["meta"]["counts"]["client"] > 0
        assert all("public_key" in n and "radio" in n for n in full["data"])
        only = client.get("/nodos", params={"kind": "repeater"}).json()["data"]
        assert only and {n["kind"] for n in only} == {"repeater"}
        box = client.get("/nodos", params={"bbox": "-10,35,5,44"}).json()["data"]
        assert 0 < len(box) <= len(full["data"]) and all(-10 <= n["lon"] <= 5 and 35 <= n["lat"] <= 44 for n in box)

        real = ctx.plugin_settings

        async def limited():          # lo que guarda Pages desde pages.yaml
            return {**await real(), "limited": True}
        ctx.plugin_settings = limited
        lim = client.get("/nodos").json()
        assert lim["meta"]["edition"] == "limited" and lim["meta"]["counts"]["client"] == 0
        assert 0 < len(lim["data"]) < len(full["data"])
        assert all(set(n) == {"id", "name", "kind", "lat", "lon", "last_advert"} for n in lim["data"])
        assert lim["meta"]["license_notices"][0]["source"] == "meshcore"
    await ctx.http.aclose()
    ctx.store.close()


def _override(ctx, **values):
    real = ctx.plugin_settings

    async def merged():
        return {**await real(), **values}
    ctx.plugin_settings = merged


async def test_update_waits_for_the_configured_days_and_can_be_switched_off(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = mod.create_plugin()
    plugin.register(ctx)
    assert await plugin.poll(NOW) is True
    assert await plugin.poll(NOW + timedelta(hours=23)) is False          # por defecto, cada día
    assert await plugin.poll(NOW + timedelta(hours=25)) is True
    _override(ctx, update_every_days=30)
    assert await plugin.poll(NOW + timedelta(days=20)) is False
    assert await plugin.poll(NOW + timedelta(days=60)) is True
    _override(ctx, update_enabled=False)
    assert await plugin.poll(NOW + timedelta(days=400)) is False
    assert await plugin.poll(NOW + timedelta(days=400), force=True) is True
    await ctx.http.aclose()
    ctx.store.close()


async def test_layer_flag_in_the_route(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = mod.create_plugin()
    plugin.register(ctx)
    app = FastAPI()
    app.include_router(ctx.routers[0])
    with TestClient(app) as client:
        assert client.get("/nodos", params={"limit": 1}).json()["meta"]["layer_enabled"] is True
        _override(ctx, map_layer=False)
        assert client.get("/nodos", params={"limit": 1}).json()["meta"]["layer_enabled"] is False
    ctx.store.close()

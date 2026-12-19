import json
from pathlib import Path

import httpx
import pytest

from dash_core.sdk import SourceUnavailable
from dash_core.testing import make_ctx
from dt_plugins.bicis import create_plugin
from dt_plugins.bicis.normalize import NETWORKS, parse_network, summarize

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURES = PLUGIN_DIR / "fixtures"
VALENBISI = json.loads((FIXTURES / "citybikes_valenbisi_2026-11-01_recorte.json").read_text(encoding="utf-8"))
BICIMAD = json.loads((FIXTURES / "citybikes_bicimad_2026-11-01_recorte.json").read_text(encoding="utf-8"))


def test_stations_of_real_network():
    stations = parse_network(VALENBISI, "valenbisi", "Valencia")
    assert len(stations) == 40
    s = stations[0]
    assert s["id"].startswith("valenbisi:") and s["city"] == "Valencia" and not s["name"].startswith("_")
    assert s["updated_at"].endswith("Z") and "+" not in s["updated_at"]            # «+00:00Z» de CityBikes normalizado
    assert all(s["bikes"] is None or s["bikes"] >= 0 for s in stations)
    assert all(s["slots"] is None or s["slots"] >= 0 for s in stations)


def test_missing_counts_stay_null_and_bad_points_are_dropped():
    payload = {"network": {"stations": [
        {"id": "a", "name": "A", "latitude": 39.0, "longitude": -0.3, "free_bikes": None, "empty_slots": None},
        {"id": "b", "name": "B", "latitude": None, "longitude": -0.3, "free_bikes": 3, "empty_slots": 1},
        {"id": "c", "name": "C", "latitude": 39.1, "longitude": -0.3, "free_bikes": 0, "empty_slots": 5,
         "extra": {"renting": False}}]}}
    a, c = parse_network(payload, "x", "X")
    assert a["bikes"] is None and a["free_slots"] is None and a["slots"] is None and a["online"] is True
    assert c["bikes"] == 0 and c["slots"] == 5 and c["online"] is False


def test_summary_counts_empty_and_full_stations():
    stations = parse_network(VALENBISI, "valenbisi", "Valencia") + parse_network(BICIMAD, "bicimad", "Madrid")
    nets = summarize(stations)
    assert {n["network"] for n in nets} == {"valenbisi", "bicimad"}
    assert sum(n["stations"] for n in nets) == 80 and {"valenbisi", "bicimad"} <= set(NETWORKS)


async def test_replay_skips_networks_without_data(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest()
    data = (await ctx.store.get_snapshot("bicis", "estaciones"))["data"]
    assert {n["network"] for n in data["networks"]} == {"valenbisi", "bicimad"}
    assert len(data["failed"]) == len(NETWORKS) - 2
    await ctx.http.aclose()
    ctx.store.close()


async def test_all_networks_down_is_a_failed_run(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    plugin = create_plugin()
    plugin.register(ctx)
    with pytest.raises(SourceUnavailable):
        await plugin.ingest()
    assert await ctx.store.get_snapshot("bicis", "estaciones") is None
    await ctx.http.aclose()
    ctx.store.close()


async def test_points_route_has_position_only(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest()
    route = next(r for r in ctx.routers[0].routes if r.path == "/puntos")
    body = await route.endpoint()
    items = body["data"]["items"]
    assert items and all(set(i) == {"id", "network", "city", "name", "lat", "lon"} for i in items)
    await ctx.http.aclose()
    ctx.store.close()

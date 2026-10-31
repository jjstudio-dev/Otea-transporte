from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from dash_core.testing import load_fixture, make_ctx
from dt_plugins.ree import _window, create_plugin
from dt_plugins.ree.normalize import DEMAND, PRICES, renewable_share, series_points

PLUGIN_DIR = Path(__file__).parents[1]


def test_prices_pvpc_hourly_and_spot_quarter_hourly():
    points = series_points(load_fixture(PLUGIN_DIR, "precios_2026-10-20.json"), PRICES)
    pvpc = [p for p in points if p.series_key == "ree.price_pvpc"]
    spot = [p for p in points if p.series_key == "ree.price_spot"]
    assert len(pvpc) == 24 and len(spot) == 96
    assert pvpc[0].at == "2026-10-19T22:00:00Z" and pvpc[0].value == 208.94 and pvpc[0].unit == "EUR/MWh"
    assert spot[1].at == "2026-10-19T22:15:00Z"                        # 00:15 de Madrid (UTC+2)


def test_demand_real_and_forecast_in_watts():
    points = series_points(load_fixture(PLUGIN_DIR, "demanda_tiempo_real_2026-10-20.json"), DEMAND)
    real = [p for p in points if p.kind == "observed"]
    fc = [p for p in points if p.kind == "forecast"]
    assert len(real) == 257 and len(fc) == 288 and {p.series_key for p in points} == {"ree.demand"}
    assert real[0].value == 25651e6 and real[0].unit == "W"


def test_renewable_share_from_balance():
    points = renewable_share(load_fixture(PLUGIN_DIR, "balance_2026-10-19_20.json"))
    assert [p.at for p in points] == ["2026-10-18T22:00:00Z", "2026-10-19T22:00:00Z"]
    assert points[0].value == pytest.approx(311999.375 / (311999.375 + 408394.845))
    assert all(0 < p.value < 1 and p.unit == "1" for p in points)


def test_window_uses_madrid_dates():
    now = datetime(2026, 10, 20, 23, 30, tzinfo=ZoneInfo("UTC"))      # ya es día 21 en Madrid
    assert _window(1, 1, now) == {"start_date": "2026-10-20T00:00", "end_date": "2026-10-22T23:59"}


async def test_tasks_ingest_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    for task in ctx.tasks:
        await task.fn()
    series = {s["series_key"] for s in await ctx.store.list_series()}
    assert series == {"ree.price_pvpc", "ree.price_spot", "ree.demand", "ree.renewable_share"}
    await ctx.http.aclose()
    ctx.store.close()


async def test_unavailable_data_fails_the_run_with_reason(tmp_path):
    body = load_fixture(PLUGIN_DIR, "error_no_disponible.json")
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(lambda r: httpx.Response(400, json=body)))
    plugin = create_plugin()
    plugin.register(ctx)
    with pytest.raises(Exception, match="disponibles"):
        await plugin.demand()
    runs = await ctx.store.recent_runs(source="ree")
    assert runs[0]["status"] == "failed" and "disponibles" in runs[0]["error"]
    await ctx.http.aclose()
    ctx.store.close()

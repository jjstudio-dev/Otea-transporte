from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dash_core.sdk import Forecast, iso, utcnow
from dash_core.testing import make_ctx
from dt_plugins.aire import create_plugin
from dt_plugins.aire.normalize import band, record, value_at

PLUGIN_DIR = Path(__file__).parents[1]


def test_band_follows_the_european_index():
    assert [band(v)["label"] for v in (0, 20, 21, 55, 80, 101)] == [
        "Buena", "Buena", "Razonable", "Moderada", "Mala", "Extremadamente mala"]
    assert band(None)["index"] is None


def test_value_at_takes_the_closest_hour_and_ignores_nulls_and_old_values():
    now = utcnow().replace(minute=0, second=0, microsecond=0)
    pts = [[iso(now - timedelta(hours=1)), 30], [iso(now), None], [iso(now + timedelta(hours=1)), 50]]
    assert value_at(pts, now) == (iso(now - timedelta(hours=1)), 30)
    assert value_at([[iso(now - timedelta(hours=9)), 30]], now) is None


async def test_route_lists_locations_with_cams_data_only(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    with_air = await ctx.store.add_location(name="Valencia", lat=39.47, lon=-0.38, timezone="UTC")
    await ctx.store.add_location(name="Sin datos", lat=42.0, lon=-3.0, timezone="UTC")
    now = utcnow().replace(minute=0, second=0, microsecond=0)
    issued = iso(now)
    rows = [Forecast("open-meteo", "cams", with_air["site_key"], var, "hourly", issued, iso(now), val)
            for var, val in (("european_aqi", 42.0), ("pm2_5", 9.5), ("pm10", 15.0), ("ozone", 70.0))]
    await ctx.store.upsert_forecast_issue(rows)
    app = FastAPI()
    for router in ctx.routers:
        app.include_router(router)
    with TestClient(app) as client:
        body = client.get("/mapa").json()
    d = body["data"]
    assert d["kind"] == "model" and d["model"] == "CAMS" and len(d["legend"]) == 6
    assert [x["name"] for x in d["locations"]] == ["Valencia"] and body["meta"]["total_count"] == 1
    one = d["locations"][0]
    assert one["aqi"] == 42 and one["band"]["label"] == "Moderada" and one["pm2_5"] == 9.5 and one["no2"] is None
    assert body["meta"]["license_notices"][0]["source"] == "cams"
    ctx.store.close()


def test_record_without_any_value_is_none():
    loc = {"id": "x", "name": "X", "lat": 1, "lon": 2}
    assert record(loc, {"european_aqi": [], "pm2_5": []}, utcnow(), None) is None

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import dt_plugins.mareografos as mod
from dash_core.sdk import ApiError
from dash_core.testing import make_ctx
from dt_plugins.mareografos import create_plugin
from dt_plugins.mareografos.normalize import (
    distance_km,
    parse_time,
    pick_stations,
    series,
    station_record,
)

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURES = PLUGIN_DIR / "fixtures"
NOW = datetime(2026, 10, 27, 0, 5, tzinfo=UTC)


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_pick_stations_keeps_spain_once_per_code():
    raw = load("ioc_stationlist_ESP_2026-10-27.json")
    picked = pick_stations(raw + raw[:3] + [{"Code": "xx", "country": "FRA", "sensor": "rad", "Lat": 1, "Lon": 1}])
    assert len(picked) == len({s["Code"] for s in picked}) == 49
    assert all(s["country"] == "ESP" and s["sensor"] for s in picked)


def test_series_uses_only_the_station_sensor_and_thins_to_ten_minutes():
    rows = load("ioc_data_barc2_2026-10-26.json")
    assert {r["sensor"] for r in rows} == {"ra2", "atm", "bat"}          # mezcla de sensores en la misma estación
    pts = series(rows, "ra2")
    assert 140 <= len(pts) <= 146 and all(0 <= v < 5 for _, v in pts)    # 24 h cada 10 min
    assert all(p[0].minute % 10 == 0 for p in pts[:-1])
    assert series(rows, "nada") == []


def test_series_drops_broken_values_but_keeps_the_last_reading():
    rows = [{"slevel": 0.5, "stime": "2026-10-26 10:00:00", "sensor": "rad"},
            {"slevel": 999.0, "stime": "2026-10-26 10:10:00", "sensor": "rad"},
            {"slevel": None, "stime": "2026-10-26 10:20:00", "sensor": "rad"},
            {"slevel": 0.6, "stime": "2026-10-26 10:23:00", "sensor": "rad"}]
    assert series(rows, "rad") == [(parse_time("2026-10-26 10:00:00"), 0.5), (parse_time("2026-10-26 10:23:00"), 0.6)]


def test_station_record_trend_age_and_stale_flag():
    st = {k: v for k, v in load("ioc_stationlist_ESP_2026-10-27.json")[0].items()}
    st.update(Code="vale", Location="Valencia ", sensor="rad", Lat=39.44, Lon=-0.31)
    rec = station_record(st, load("ioc_data_vale_2026-10-26.json"), NOW)
    assert rec["code"] == "vale" and rec["name"] == "Valencia" and rec["observed_at"] == "2026-10-27T00:00:00Z"
    assert rec["age_s"] == 300 and rec["stale"] is False and rec["unit"] == "m"
    assert rec["trend"] in {"subiendo", "bajando", "estable"} and rec["min_24h"] <= rec["level_m"] <= rec["max_24h"]
    assert rec["series"][0][0] == "2026-10-26T00:00:00Z" and rec["series"][-1][0] == rec["observed_at"]
    old = station_record(st, load("ioc_data_vale_2026-10-26.json"), datetime(2026, 10, 27, 6, tzinfo=UTC))
    assert old["stale"] is True
    assert station_record(st, [], NOW) is None


def test_distance_madrid_valencia():
    assert 300 < distance_km(40.42, -3.70, 39.47, -0.38) < 320


async def test_poll_and_routes_from_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "utcnow", lambda: NOW)
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    snap = (await ctx.store.get_snapshot("mareografos", "estaciones"))["data"]
    # La fixture solo trae datos de Valencia y del Port de Barcelona; las otras 47 reciben una lista vacía y se omiten
    assert sorted(s["code"] for s in snap["stations"]) == ["barc2", "vale"]

    app = FastAPI()
    for router in ctx.routers:
        app.include_router(router)
    with TestClient(app) as client:
        body = client.get("/estaciones").json()
        assert body["meta"]["total_count"] == 2 and "series" not in body["data"][0]
        assert body["meta"]["license_notices"][0]["source"] == "mareografos"
        near = client.get("/estaciones", params={"lat": 41.4, "lon": 2.2, "radius_km": 50}).json()["data"]
        assert [s["code"] for s in near] == ["barc2"] and near[0]["distance_km"] < 5
        one = client.get("/estaciones/VALE").json()["data"]
        assert one["code"] == "vale" and len(one["series"]) > 100
        with pytest.raises(ApiError):
            client.get("/estaciones/zzzz")
    await ctx.http.aclose()
    ctx.store.close()


async def test_routes_before_first_poll_say_not_ready(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    app = FastAPI()
    for router in ctx.routers:
        app.include_router(router)
    with TestClient(app) as client, pytest.raises(ApiError) as e:
        client.get("/estaciones")
    assert e.value.status == 404 and e.value.code == "NOT_READY"
    await ctx.http.aclose()
    ctx.store.close()


@pytest.mark.live
async def test_live_spanish_stations(tmp_path):
    import httpx

    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.AsyncHTTPTransport(retries=1))
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    stations = (await ctx.store.get_snapshot("mareografos", "estaciones"))["data"]["stations"]
    assert len(stations) >= 30
    fresh = [s for s in stations if not s["stale"]]
    assert len(fresh) >= 25 and all(-10 < s["level_m"] < 10 for s in fresh)
    await ctx.http.aclose()
    ctx.store.close()

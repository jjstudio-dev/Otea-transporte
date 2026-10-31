from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from dash_core.sdk import parse_iso
from dash_core.testing import load_fixture, make_app, make_ctx, make_registry, make_settings
from dt_plugins.nieve import create_plugin
from dt_plugins.nieve.normalize import (
    ZONES,
    load_catalog,
    nearby,
    point_series,
    snow_quality,
    station_summary,
)

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURE = "forecast_hintertux_sierranevada_2026-10-21.json"
NOW = "2026-10-21T09:00:00Z"                      # dentro de la fixture, sea cual sea el día


def test_catalog_is_consistent():
    cat = load_catalog()
    ids = [st["id"] for st in cat]
    assert len(ids) == len(set(ids)) >= 40
    assert {st["zona"] for st in cat} == set(ZONES)
    for st in cat:
        assert -90 < st["lat"] < 90 and -180 < st["lon"] < 180
        assert 500 <= st["base"] < st["cima"] <= 4000, st["id"]
        assert st["url"] is None or st["url"].startswith("https://"), st["id"]


def test_nearby_orders_by_distance():
    cat = load_catalog()
    madrid = {"lat": 40.4168, "lon": -3.7038}
    near = nearby(cat, [madrid], 150)
    assert near[:2] == ["navacerrada", "valdesqui"] or set(near[:2]) == {"navacerrada", "valdesqui"}
    assert "la-pinilla" in near and "baqueira" not in near
    assert nearby(cat, [{"lat": 28.1, "lon": -15.4}], 150) == []           # Canarias: ninguna


def test_point_series_from_real_multi_point_fixture():
    series = point_series(load_fixture(PLUGIN_DIR, FIXTURE))
    assert len(series) == 4
    top = series[1]                                                         # Hintertux a 3250 m
    assert set(top) >= {"snowfall", "snow_depth", "temperature_2m", "freezing_level_height"}
    assert all(t.endswith("Z") for t, _ in top["snowfall"])
    assert max(v for _, v in top["snowfall"] if v is not None) < 0.2       # cm -> m
    assert max(v for _, v in top["snow_depth"] if v is not None) >= 0.05   # el glaciar acumula algo
    assert sum(v for _, v in top["snowfall"] if v is not None) > 0.1       # y nieva en la previsión


def test_station_summary_hintertux_and_sierra_nevada():
    cat = {st["id"]: st for st in load_catalog()}
    s = point_series(load_fixture(PLUGIN_DIR, FIXTURE))
    hx = station_summary(cat["hintertux"], s[0], s[1], NOW)
    assert sum(d["snowfall_m"] for d in hx["forecast"]) > 0.1               # nevadas previstas en la cima
    assert hx["depth_top_m"] is not None and hx["temp_top"] < hx["temp_base"]
    assert hx["new_72h_m"] >= hx["new_24h_m"] >= 0
    assert len(hx["forecast"]) == 7 and hx["forecast"][0]["from"] == NOW
    sn = station_summary(cat["sierra-nevada"], s[2], s[3], NOW)
    assert sn["depth_top_m"] == 0 and sn["quality"]["code"] == "none"
    assert sn["temp_top"] < sn["temp_base"]                                 # la cota se nota


@pytest.mark.parametrize(("kw", "code"), [
    (dict(depth_m=0.0, new_24h_m=0.0, new_72h_m=0.0, temp_now=5, tmax_72h=8, tmin_72h=2, gust_24h=3), "none"),
    (dict(depth_m=0.5, new_24h_m=0.2, new_72h_m=0.3, temp_now=-6, tmax_72h=-3, tmin_72h=-9, gust_24h=20), "wind"),
    (dict(depth_m=0.5, new_24h_m=0.1, new_72h_m=0.3, temp_now=-6, tmax_72h=-3, tmin_72h=-9, gust_24h=8), "powder"),
    (dict(depth_m=0.5, new_24h_m=0.0, new_72h_m=0.1, temp_now=3, tmax_72h=4, tmin_72h=-1, gust_24h=5), "wet"),
    (dict(depth_m=0.8, new_24h_m=0.0, new_72h_m=0.0, temp_now=-1, tmax_72h=6, tmin_72h=-5, gust_24h=5), "spring"),
    (dict(depth_m=0.8, new_24h_m=0.0, new_72h_m=0.0, temp_now=-4, tmax_72h=-1, tmin_72h=-8, gust_24h=5), "hard"),
    (dict(depth_m=0.8, new_24h_m=0.0, new_72h_m=0.0, temp_now=0, tmax_72h=1, tmin_72h=-1, gust_24h=5), "packed"),
])
def test_snow_quality_cases(kw, code):
    assert snow_quality(**kw)["code"] == code


async def test_ingest_writes_snapshots_for_nearby_stations(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest(parse_iso(NOW))                                     # sin ubicaciones: nada
    await ctx.store.add_location(name="Madrid", lat=40.4168, lon=-3.7038)
    ids, auto = await plugin.selection()
    assert auto and "navacerrada" in ids
    await plugin.ingest(parse_iso(NOW))
    snap = await ctx.store.get_snapshot("nieve", ids[0])
    assert snap and snap["data"]["at"] == NOW and "quality" in snap["data"]
    await ctx.http.aclose()
    ctx.store.close()


async def test_points_are_batched(tmp_path):
    calls = []
    raw = load_fixture(PLUGIN_DIR, FIXTURE)

    def handler(request):
        calls.append(request.url.params["elevation"].count(",") + 1)
        return httpx.Response(200, json=raw)
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(handler))
    plugin = create_plugin()
    plugin.register(ctx)
    await ctx.store.kv_set("nieve:seleccion", {"ids": [st["id"] for st in load_catalog()][:12]})
    await plugin.ingest(parse_iso(NOW))
    assert calls == [20, 4]                                                 # 12 estaciones = 24 puntos
    await ctx.http.aclose()
    ctx.store.close()


def test_routes_select_and_summarize(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent)
    client = TestClient(make_app(settings, make_registry(settings)))
    with client:
        cat = client.get("/v1/x/nieve/estaciones").json()["data"]
        assert cat["automatic"] and len(cat["stations"]) >= 40 and not any(s["selected"] for s in cat["stations"])
        r = client.put("/v1/x/nieve/seleccion", json={"ids": ["hintertux", "nope"]})
        assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_PARAMETER"
        r = client.put("/v1/x/nieve/seleccion", json={"ids": ["hintertux", "sierra-nevada"]})
        assert r.status_code == 200 and r.json()["data"] == {"automatic": False, "ids": ["hintertux", "sierra-nevada"]}
        body = client.get("/v1/x/nieve/resumen").json()
        assert [s["id"] for s in body["data"]["stations"]] == ["hintertux", "sierra-nevada"]
        assert "nieve" in body["meta"]["freshness"]
        r = client.put("/v1/x/nieve/seleccion", json={"ids": None})
        assert r.json()["data"]["automatic"] is True


async def test_nearby_heavy_snow_and_wind(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await ctx.store.kv_set("nieve:seleccion", {"ids": ["baqueira", "formigal", "cerler"]})
    base = {"lat": 42.7, "lon": 0.9, "at": NOW, "url": None, "quality": {"label": "Polvo"}}
    await ctx.store.put_snapshot("nieve", "baqueira", {**base, "name": "Baqueira Beret", "gust_top": 5,
                                                       "forecast": [{"snowfall_m": 0.45}]}, 3600)
    await ctx.store.put_snapshot("nieve", "formigal", {**base, "name": "Formigal", "gust_top": 30,
                                                       "forecast": [{"snowfall_m": 0.05}]}, 3600)
    await ctx.store.put_snapshot("nieve", "cerler", {**base, "name": "Cerler", "gust_top": 5,
                                                     "forecast": [{"snowfall_m": 0.0}]}, 3600)
    items = {i.id: i for i in await plugin.nearby([])}
    assert set(items) == {"nieve:baqueira", "nieve:formigal"}
    assert items["nieve:baqueira"].level == "orange" and "45 cm" in items["nieve:baqueira"].title
    assert items["nieve:formigal"].level == "yellow" and "108 km/h" in items["nieve:formigal"].title
    await ctx.http.aclose()
    ctx.store.close()

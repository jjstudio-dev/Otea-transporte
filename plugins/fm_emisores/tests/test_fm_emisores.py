import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import dt_plugins.fm_emisores as mod
from dash_core.sdk import ApiError
from dash_core.testing import make_ctx
from dt_plugins.fm_emisores.normalize import group_sites, nearest, parse_coord, parse_quantity, parse_sheet

PLUGIN_DIR = Path(__file__).parents[1]
ROWS = json.loads(
    (PLUGIN_DIR / "fixtures" / "ministerio_fm_local_valencianas_2026-10-29.json").read_text(encoding="utf-8"))
# Fila real del fichero del País Vasco con los segundos mal escritos («43N16120»)
BAD = ["Guipúzcoa", "S SEBASTIAN", 105.8, "ETRS89", "001W5610", "43N16120", "300 m", "10,7 m", "307 m", "", "2 kW", "V",
       "D"]


def test_coordinates_in_degrees_minutes_seconds():
    assert parse_coord("000W2800") == -0.46667 and parse_coord("38N4000") == 38.66667
    assert parse_coord("015W2530") == -15.425 and parse_coord("28N0800") == 28.13333
    assert parse_coord("43N16120") is None and parse_coord("38N4075") is None and parse_coord("") is None


def test_quantities_with_comma_units_and_missing_unit():
    kw = {"kw": 1000.0, "w": 1.0}
    assert parse_quantity("0,497  kW", kw) == 497.0 and parse_quantity("2 KW", kw) == 2000.0
    assert parse_quantity("500 W", kw) == 500.0 and parse_quantity("2", kw) == 2000.0
    assert parse_quantity("", kw) is None and parse_quantity("10,7 m", {"m": 1.0}) == 10.7


def test_sheet_parses_real_valencian_file_and_drops_bad_rows():
    rows, dropped = parse_sheet(ROWS)
    assert dropped == 0 and len(rows) > 40
    first = rows[0]
    assert (first["province"], first["locality"], first["mhz"]) == ("Alicante/Alacant", "ALCOY", 90.1)
    assert first["lat"] == 38.66667 and first["lon"] == -0.46667 and first["altitude_m"] == 840.0
    assert first["antenna_m"] == 20.0 and first["erp_w"] == 1000.0 and first["polarization"] == "M"
    got, dropped = parse_sheet([ROWS[2], BAD])           # solo la cabecera y la fila mala
    assert got == [] and dropped == 1
    assert parse_sheet([["nada"]]) == ([], 0)


def test_sites_group_frequencies_of_the_same_place():
    rows, _ = parse_sheet(ROWS)
    sites = group_sites(rows)
    assert len(sites) < len(rows)
    alcoy = [s for s in sites if s["locality"] == "ALCOY" and abs(s["lat"] - 38.66889) < 0.01]
    assert alcoy and len(alcoy[0]["frequencies"]) >= 2
    assert alcoy[0]["frequencies"] == sorted(alcoy[0]["frequencies"], key=lambda f: f["mhz"])
    assert len({s["id"] for s in sites}) == len(sites)


def test_nearest_orders_by_distance():
    sites = group_sites(parse_sheet(ROWS)[0])
    got = nearest(sites, 38.7, -0.47, 30, 3)
    assert 0 < len(got) <= 3 and got == sorted(got, key=lambda s: s["distance_km"])


def test_shipped_directory_covers_spain():
    doc = json.loads((PLUGIN_DIR / "data" / "emisores.json").read_text(encoding="utf-8"))
    assert doc["count"] == len(doc["sites"]) >= 2000 and len(doc["files"]) >= 30
    assert all(26 <= s["lat"] <= 45 and -20 <= s["lon"] <= 6 for s in doc["sites"])
    provinces = {s["province"] for s in doc["sites"]}
    assert len(provinces) >= 45 and any("Palmas" in p for p in provinces)       # también Canarias
    assert len({s["id"] for s in doc["sites"]}) == doc["count"]


async def test_route_by_location_point_and_bbox(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    mod.create_plugin().register(ctx)
    loc = await ctx.store.add_location(name="Valencia", lat=39.47, lon=-0.376, timezone="UTC")
    app = FastAPI()
    app.include_router(ctx.routers[0])
    with TestClient(app) as client:
        by_loc = client.get("/emisores", params={"location_id": loc["id"], "radius_km": 40, "limit": 4}).json()
        assert by_loc["data"] and by_loc["data"][0]["distance_km"] <= 40
        assert by_loc["meta"]["license_notices"][0]["source"] == "fm_emisores"
        by_pt = client.get("/emisores", params={"lat": 39.47, "lon": -0.376, "radius_km": 40, "limit": 4})
        by_pt = by_pt.json()["data"]
        assert [r["id"] for r in by_pt] == [r["id"] for r in by_loc["data"]]
        box = client.get("/emisores", params={"bbox": "-1,39,0,40", "limit": 5000}).json()["data"]
        assert box and all(-1 <= r["lon"] <= 0 and 39 <= r["lat"] <= 40 for r in box)
        with pytest.raises(ApiError):          # el manejador de errores es del servidor, no de este FastAPI mínimo
            client.get("/emisores", params={"location_id": "nope"})
    ctx.store.close()


NOW = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)


def _plugin(tmp_path, *, shipped_sites=0):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = mod.create_plugin()
    plugin.register(ctx)
    plugin.PAUSE_S = 0
    plugin.shipped = {"sites": [{}] * shipped_sites, "generated": None}
    return ctx, plugin


def _override(ctx, **values):
    real = ctx.plugin_settings

    async def merged():
        return {**await real(), **values}
    ctx.plugin_settings = merged


async def test_update_reads_ministry_files_and_waits_a_month(tmp_path):
    pytest.importorskip("xlrd")
    ctx, plugin = _plugin(tmp_path)
    assert await plugin.update(NOW) is True
    doc = await plugin._doc()
    assert doc["fetched_at"] == "2026-10-29T12:00:00Z" and doc["count"] > 30 and len(doc["files"]) == 1
    assert doc["files"][0]["url"].endswith("emisorasfm-local-valencianas.xls") and doc["dropped_rows"] == 0
    assert await plugin.update(NOW + timedelta(days=29)) is False        # aún no toca
    assert await plugin.update(NOW + timedelta(days=31)) is True
    _override(ctx, update_every_days=1)
    assert await plugin.update(NOW + timedelta(days=33)) is True
    await ctx.http.aclose()
    ctx.store.close()


async def test_update_can_be_switched_off_and_never_replaces_with_a_broken_read(tmp_path):
    pytest.importorskip("xlrd")
    ctx, plugin = _plugin(tmp_path)
    _override(ctx, update_enabled=False)
    assert await plugin.update(NOW) is False and (await plugin._doc())["sites"] == []
    assert await plugin.update(NOW, force=True) is True                    # a mano, aunque esté apagada
    ctx2, big = _plugin(tmp_path / "b", shipped_sites=2499)
    assert await big.update(NOW) is False           # una lectura rota no pisa la copia
    assert (await big._doc())["sites"] == big.shipped["sites"]
    for c in (ctx, ctx2):
        await c.http.aclose()
        c.store.close()


async def test_layer_flag_in_the_route(tmp_path):
    ctx, plugin = _plugin(tmp_path, shipped_sites=1)
    plugin.shipped = json.loads((PLUGIN_DIR / "data" / "emisores.json").read_text(encoding="utf-8"))
    app = FastAPI()
    app.include_router(ctx.routers[0])
    with TestClient(app) as client:
        assert client.get("/emisores", params={"limit": 1}).json()["meta"]["layer_enabled"] is True
        _override(ctx, map_layer=False)
        assert client.get("/emisores", params={"limit": 1}).json()["meta"]["layer_enabled"] is False
    ctx.store.close()

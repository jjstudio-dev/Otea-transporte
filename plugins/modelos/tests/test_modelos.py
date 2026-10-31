from datetime import UTC, datetime
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("eccodes")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from dash_core.sdk import ApiError  # noqa: E402
from dash_core.testing import make_ctx  # noqa: E402
from dt_plugins.modelos import build_step, create_plugin, grib  # noqa: E402
from dt_plugins.modelos.fuentes import ECMWF_AIFS, ECMWF_IFS, ICON_EU, ecmwf_rangos, ecmwf_url, icon_url  # noqa: E402
from dt_plugins.modelos.normalize import (  # noqa: E402
    Grid,
    axes,
    convert,
    crop,
    decode,
    encode,
    precipitation_rate,
    value_at,
)

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURES = PLUGIN_DIR / "fixtures"
ICON_FIXTURE = FIXTURES / "icon-eu_2026102700_006_recorte.grib2.bz2"
ECMWF_FIXTURE = FIXTURES / "ecmwf-ifs_20261027000000-6h_recorte.grib2"


# ------------------------------------------------------------------ normalización pura
def test_axes_wrap_longitudes_and_scan_direction():
    lats, lons = axes(29.5, 336.5, 0.0625, 0.0625, 3, 2, True)
    assert lats.tolist() == [29.5, 29.5625] and lons.tolist() == [-23.5, -23.4375, -23.375]
    lats, _ = axes(90.0, 180.0, 0.25, 0.25, 2, 3, False)
    assert lats.tolist() == [90.0, 89.75, 89.5]


def test_crop_orders_north_to_south_and_west_to_east():
    lats = np.array([10.0, 11.0, 12.0])                 # sur → norte, como ICON-EU
    lons = np.array([-1.0, 0.0, 1.0, 2.0])
    values = np.arange(12.0).reshape(3, 4)              # fila = latitud
    g = crop(values, lats, lons, [-0.5, 10.5, 2.0, 12.0])
    assert g.bbox == [0.0, 11.0, 2.0, 12.0] and (g.nx, g.ny, g.dx, g.dy) == (3, 2, 1.0, 1.0)
    assert g.values.tolist() == [[9.0, 10.0, 11.0], [5.0, 6.0, 7.0]]     # primera fila = 12° N
    with pytest.raises(ValueError):
        crop(values, lats, lons, [20.0, 20.0, 30.0, 30.0])


def test_encode_decode_round_trip_keeps_nulls():
    values = np.array([[1.5, np.nan], [-3.25, 40.0]])
    payload = encode(values)
    assert payload["encoding"] == "u16le-b64" and payload["min"] == -3.25 and payload["max"] == 40.0
    back = decode(payload, 2, 2)
    assert np.isnan(back[0, 1]) and np.allclose(back[~np.isnan(back)], [1.5, -3.25, 40.0], atol=1e-3)
    empty = encode(np.full((2, 2), np.nan))
    assert empty["min"] is None and np.isnan(decode(empty, 2, 2)).all()
    flat = decode(encode(np.full((1, 2), 7.0)), 2, 1)
    assert flat.tolist() == [[7.0, 7.0]]


def test_convert_marks_missing_and_changes_units():
    out = convert(np.array([273.15, 9999.0]), offset=-273.15, missing=9999.0)
    assert out[0] == pytest.approx(0.0) and np.isnan(out[1])


def test_precipitation_rate_from_accumulation():
    now, prev = np.array([3.0, 1.0]), np.array([0.0, 1.2])
    assert precipitation_rate(now, prev, 3).tolist() == [1.0, 0.0]          # negativo por redondeo → 0
    assert precipitation_rate(now, None, 0).tolist() == [0.0, 0.0]


def test_value_at_is_bilinear_and_none_outside():
    g = Grid(np.array([[0.0, 10.0], [20.0, 30.0]]), west=0.0, south=0.0, east=1.0, north=1.0, dx=1.0, dy=1.0)
    assert value_at(g, 0.5, 0.5) == pytest.approx(15.0)
    assert value_at(g, 1.0, 0.0) == pytest.approx(0.0) and value_at(g, 2.0, 0.0) is None


# ------------------------------------------------------------------ fuentes
def test_steps_and_cycles():
    assert ICON_EU.pasos(120, 3)[-3:] == [114, 117, 120] and len(ICON_EU.pasos(120, 3)) == 41
    hourly = ICON_EU.pasos(120, 1)
    assert hourly[:3] == [0, 1, 2] and 79 not in hourly and 81 in hourly and hourly[-1] == 120
    assert ECMWF_IFS.pasos(120, 1)[:2] == [0, 3]
    now = datetime(2026, 10, 22, 9, 30, tzinfo=UTC)
    cands = ICON_EU.candidatas(now, {0, 12})
    assert cands[0] == datetime(2026, 10, 22, 0, tzinfo=UTC) and cands[1] == datetime(2026, 10, 21, 12, tzinfo=UTC)
    assert ECMWF_IFS.candidatas(now, {6})[0] == datetime(2026, 10, 22, 0, tzinfo=UTC)   # 6 no existe: sus pasadas


def test_urls_match_the_real_layout():
    run = datetime(2026, 10, 22, 0, tzinfo=UTC)
    assert icon_url(run, "t_2m", 6).endswith(
        "/icon-eu/grib/00/t_2m/icon-eu_europe_regular-lat-lon_single-level_2026102200_006_T_2M.grib2.bz2")
    assert ecmwf_url(run, 6, "index") == ("https://data.ecmwf.int/forecasts/20261022/00z/ifs/0p25/oper/"
                                          "20261022000000-6h-oper-fc.index")


def test_aifs_steps_cycles_and_url():
    assert ECMWF_AIFS.pasos(120, 1)[:3] == [0, 6, 12] and ECMWF_AIFS.pasos(120, 3)[-1] == 120
    assert len(ECMWF_AIFS.pasos(120, 3)) == 21
    now = datetime(2026, 10, 27, 15, 30, tzinfo=UTC)
    assert ECMWF_AIFS.candidatas(now, {0, 6, 12, 18})[0] == datetime(2026, 10, 27, 6, tzinfo=UTC)   # 8 h de retraso
    assert ecmwf_url(datetime(2026, 10, 27, 6, tzinfo=UTC), 12, "grib2", ECMWF_AIFS.ruta) == (
        "https://data.ecmwf.int/forecasts/20261027/06z/aifs-single/0p25/oper/20261027060000-12h-oper-fc.grib2")


def test_ecmwf_index_keeps_surface_fields_only():
    index = (FIXTURES / "ecmwf-ifs_20261027000000-6h_recorte.index").read_text(encoding="utf-8")
    spans = ecmwf_rangos(index + '{"param": "2t", "levtype": "pl", "levelist": "850", "_offset": 1, "_length": 1}\n',
                         ["2t", "msl"])
    assert set(spans) == {"2t", "msl"} and spans["2t"][0] == 0


# ------------------------------------------------------------------ GRIB real (recorte)
def test_icon_fixture_decodes_ten_real_fields():
    fields = grib.messages(ICON_FIXTURE.read_bytes())
    assert [f.short_name for f in fields] == ["2t", "tp", "10u", "10v", "CLCT", "prmsl", "max_i10fg",
                                                     "CAPE_ML", "HZEROCL", "SNOWLMT"]
    assert fields[0].values.shape == (33, 33) and fields[0].lats[0] < fields[0].lats[-1]
    with pytest.raises(ValueError):
        grib.pick(fields, "cape")


def test_decoding_from_several_threads_in_a_fresh_process():
    """Al arrancar se decodifican los dos modelos a la vez: sin serializar, eccodes falla al iniciarse en hilos."""
    import subprocess
    import sys

    code = ("import importlib, importlib.util as u, sys, threading; pkg, grib2 = sys.argv[1:]; "
            "s = u.spec_from_file_location('modelos', pkg + '/__init__.py', submodule_search_locations=[pkg]); "
            "sys.modules['modelos'] = m = u.module_from_spec(s); s.loader.exec_module(m); "
            "grib = importlib.import_module('modelos.grib'); b = open(grib2, 'rb').read(); out = []; "
            "ts = [threading.Thread(target=lambda: out.append(len(grib.messages(b)))) for _ in range(6)]; "
            "[t.start() for t in ts]; [t.join() for t in ts]; print(out)")
    r = subprocess.run([sys.executable, "-c", code, str(PLUGIN_DIR), str(ECMWF_FIXTURE)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "ECCODES ERROR" not in r.stderr, r.stderr
    assert r.stdout.strip() == str([7] * 6)


def test_build_step_converts_units_and_derives_wind():
    fields = {c.clave: grib.pick(grib.messages(ICON_FIXTURE.read_bytes()), c.short_name) for c in ICON_EU.campos}
    grids, acc = build_step(ICON_EU, fields, None, 6)
    t = grids["temperature_2m"].values
    assert -5 < t.min() < t.max() < 25                                  # octubre, 06 UTC, centro peninsular
    assert 1000 < grids["pressure_msl"].values.mean() < 1040
    assert 0 <= grids["cloud_cover"].values.min() and grids["cloud_cover"].values.max() <= 100
    assert (grids["precipitation"].values == 0).all() and acc is not None   # paso sin anterior
    speed = grids["wind_speed_10m"].values
    assert np.allclose(speed, np.hypot(grids["wind_u_10m"].values, grids["wind_v_10m"].values))
    assert grids["temperature_2m"].north > grids["temperature_2m"].south
    assert 0 < grids["vmax_10m"].values.max() < 80 and (grids["vmax_10m"].values >= 0).all()
    assert grids["cape_ml"].values.min() >= 0 and grids["hzerocl"].values.max() < 7000
    snow = grids["snowlmt"].values                                      # 9999 = sin cota: debe quedar como NaN
    assert np.isnan(snow).any() or snow.max() < 9000


def test_build_step_ecmwf_canarias_units():
    msgs = grib.messages(ECMWF_FIXTURE.read_bytes())
    fields = {c.clave: grib.pick(msgs, c.short_name) for c in ECMWF_IFS.campos}
    grids, _ = build_step(ECMWF_IFS, fields, None, 6)
    g = grids["temperature_2m"]
    assert g.south >= 27.0 and g.west < -17 and 10 < g.values.mean() < 30
    assert grids["cloud_cover"].values.max() <= 100 and grids["cloud_cover"].values.max() > 1   # fracción → %


# ------------------------------------------------------------------ ingesta y rutas (replay)
async def test_ingest_both_models_and_serve_grids(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest_icon_eu()
    await plugin.ingest_ecmwf()
    icon = (await ctx.store.get_snapshot("modelos", "catalog:icon-eu"))["data"]
    assert icon["status"] == "ok" and len(icon["steps"]) == 41 and icon["steps"][-1]["step_h"] == 120
    assert set(icon["variables"]) == {"temperature_2m", "precipitation", "cloud_cover", "pressure_msl",
                                      "wind_speed_10m", "wind_u_10m", "wind_v_10m", "vmax_10m", "cape_ml", "hzerocl",
                                      "snowlmt"}
    ecmwf = (await ctx.store.get_snapshot("modelos", "catalog:ecmwf-ifs"))["data"]
    assert "vmax_10m" in ecmwf["variables"] and "cape_ml" not in ecmwf["variables"]   # sin equivalente en IFS
    assert icon["variables"]["temperature_2m"]["unit"] == "°C"
    stamp = await ctx.store.kv_get("modelos:icon-eu:ciclo")
    assert stamp == icon["cycle"]
    await plugin.ingest_icon_eu()                                       # misma pasada: no la repite
    assert len(list((tmp_path / "data" / "modelos" / "icon-eu").iterdir())) == 1

    app = FastAPI()
    for router in ctx.routers:
        app.include_router(router)
    with TestClient(app) as client:
        cat = client.get("/catalogo").json()
        assert [m["status"] for m in cat["data"]["models"]] == ["ok", "ok", "pending"]   # AIFS aún no se ha leído
        assert {n["source"] for n in cat["meta"]["license_notices"]} == {"modelos"}
        body = client.get("/ecmwf-ifs/temperature_2m/6").json()
        data = body["data"]
        assert data["unit"] == "°C" and data["valid_at"].endswith("Z") and data["issued_at"] == \
            (await ctx.store.get_snapshot("modelos", "catalog:ecmwf-ifs"))["data"]["issued_at"]
        values = decode(data, data["nx"], data["ny"])
        assert values.shape == (9, 21) and 10 < np.nanmean(values) < 30
        assert body["meta"]["license_notices"][0]["license"] == "CC BY 4.0"
        with pytest.raises(ApiError):
            client.get("/icon-eu/temperature_2m/7")                     # paso que no existe con cada_h=3
        with pytest.raises(ApiError):
            client.get("/gfs/temperature_2m/0")
    await ctx.http.aclose()
    ctx.store.close()


async def test_aifs_ingest_every_six_hours_without_gusts(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest_aifs()
    cat = (await ctx.store.get_snapshot("modelos", "catalog:ecmwf-aifs"))["data"]
    assert cat["status"] == "ok" and [s["step_h"] for s in cat["steps"]][:3] == [0, 6, 12] and len(cat["steps"]) == 21
    assert set(cat["variables"]) == {"temperature_2m", "precipitation", "cloud_cover", "pressure_msl", "wind_speed_10m",
                                     "wind_u_10m", "wind_v_10m"}                    # sin rachas ni CAPE
    assert cat["attribution"].startswith("ECMWF AIFS")
    await ctx.http.aclose()
    ctx.store.close()


async def test_disabled_model_does_nothing(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    defaults = await ctx.plugin_settings()

    async def settings():
        return {**defaults, "ecmwf": False}
    ctx.plugin_settings = settings
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest_ecmwf()
    assert await ctx.store.get_snapshot("modelos", "catalog:ecmwf-ifs") is None
    await ctx.http.aclose()
    ctx.store.close()


@pytest.mark.live
async def test_live_latest_cycles_24h(tmp_path):
    """Contra DWD y ECMWF reales: la última pasada disponible, solo hasta +24 h (unos 50 MB de ICON-EU)."""
    import httpx

    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.AsyncHTTPTransport(retries=1))
    defaults = await ctx.plugin_settings()

    async def settings():
        return {**defaults, "horas": 24}
    ctx.plugin_settings = settings
    plugin = create_plugin()
    plugin.register(ctx)
    for model, ingest in (("icon-eu", plugin.ingest_icon_eu), ("ecmwf-ifs", plugin.ingest_ecmwf),
                          ("ecmwf-aifs", plugin.ingest_aifs)):
        await ingest()
        cat = (await ctx.store.get_snapshot("modelos", f"catalog:{model}"))["data"]
        assert cat["status"] == "ok" and cat["steps"][-1]["step_h"] == 24
        t = cat["variables"]["temperature_2m"]
        assert -30 < t["min"] < t["max"] < 50
        if model != "ecmwf-aifs":                                       # AIFS no publica rachas
            gust = cat["variables"]["vmax_10m"]
            assert 0 <= gust["min"] < gust["max"] < 90
    icon = (await ctx.store.get_snapshot("modelos", "catalog:icon-eu"))["data"]["variables"]
    assert icon["cape_ml"]["min"] >= 0 and 0 < icon["hzerocl"]["max"] < 7000 and "snowlmt" in icon
    await ctx.http.aclose()
    ctx.store.close()


async def test_previous_cycle_and_change_route(tmp_path, monkeypatch):
    """ la pasada vigente pasa a ser la anterior y /cambio compara la misma hora válida."""
    import dt_plugins.modelos as mod

    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    for now in (datetime(2026, 10, 22, 5, tzinfo=UTC), datetime(2026, 10, 22, 17, tzinfo=UTC)):
        monkeypatch.setattr(mod, "utcnow", lambda now=now: now)
        await plugin.ingest_icon_eu()
    cat = (await ctx.store.get_snapshot("modelos", "catalog:icon-eu"))["data"]
    assert cat["cycle"] == "2026102212" and cat["previous"] == {"cycle": "2026102200",
                                                                "issued_at": "2026-10-22T00:00:00Z"}
    assert len([p for p in (tmp_path / "data" / "modelos" / "icon-eu").iterdir()]) == 2

    app = FastAPI()
    for router in ctx.routers:
        app.include_router(router)
    with TestClient(app) as client:
        data = client.get("/icon-eu/temperature_2m/6/cambio").json()["data"]
        assert data["kind"] == "difference" and data["previous_step_h"] == 18
        assert data["valid_at"] == "2026-10-22T18:00:00Z" and data["min"] == 0 and data["max"] == 0
        with pytest.raises(ApiError):
            client.get("/icon-eu/temperature_2m/117/cambio")      # la anterior no llega a +129 h
        with pytest.raises(ApiError):
            client.get("/ecmwf-ifs/temperature_2m/6/cambio")      # sin pasada anterior
    await ctx.http.aclose()
    ctx.store.close()

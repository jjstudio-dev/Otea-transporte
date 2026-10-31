import copy
import json
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dash_core.sdk import WeightedRateLimiter
from dash_core.testing import load_fixture, make_ctx
from dt_plugins.europa_plus import FEEDS, create_plugin
from dt_plugins.europa_plus.normalize import attach_alerts, country_alerts, highlights, scope_cities, weather_rows

PLUGIN_DIR = Path(__file__).parents[1]
CATALOG = json.loads((PLUGIN_DIR / "catalogo" / "ciudades.json").read_text(encoding="utf-8"))
BY_ID = {c["id"]: c for c in CATALOG["cities"]}
# En el orden de las coordenadas del fixture: Open-Meteo devuelve la lista en ese mismo orden
SIX = [BY_ID[i] for i in ("es-madrid", "fr-paris", "de-berlin", "gb-london", "it-rome", "no-oslo")]
NOW = datetime(2026, 10, 29, 17, 30, tzinfo=UTC)         # cuando se guardaron los fixtures


def test_catalog_scopes_thresholds_and_countries():
    assert len(CATALOG["cities"]) == 1462
    europa = scope_cities(CATALOG, "europa", 150_000, 750_000)
    mundo = scope_cities(CATALOG, "mundo", 150_000, 750_000)
    assert len(europa) == 435 and len(mundo) == 435 + 676 and {c["region"] for c in europa} == {"europa"}
    assert len({c["id"] for c in CATALOG["cities"]}) == len(CATALOG["cities"])         # ids únicos
    # Subir el umbral quita núcleos, pero las capitales entran siempre
    strict = scope_cities(CATALOG, "europa", 500_000, 0)
    assert len(strict) == 152 and sum(c["capital"] for c in strict) == sum(c["capital"] for c in europa)
    assert len(scope_cities(CATALOG, "mundo", 100_000, 500_000)) == 1462
    madrid = next(c for c in europa if c["id"] == "es-madrid")
    assert madrid["capital"] and madrid["iso2"] == "ES" and 40 < madrid["lat"] < 41
    assert not any(c["iso2"] == "KZ" for c in europa)
    assert any(not c["capital"] and c["pop"] < 500_000 for c in europa)    # núcleos medianos, no solo las principales
    assert {c["iso2"] for c in europa} >= {"ES", "FR", "DE", "GB", "NO", "IT", "PT", "PL"}
    assert set(FEEDS) - {"CY"} <= {c["iso2"] for c in mundo}


def test_names_have_no_invisible_characters():
    # «Granada» + U+200E (marca de dirección de texto) rompía el dibujo de etiquetas de Cesium
    bad = [c["id"] for c in CATALOG["cities"]
           if any(unicodedata.category(ch) in ("Cf", "Cc") for ch in c["name"] + c["country"])]
    assert bad == []


def test_weather_rows_from_real_batch():
    rows = weather_rows(load_fixture(PLUGIN_DIR, "open_meteo_lote_6_capitales_2026-10-29.json"), SIX)
    assert len(SIX) == 6 and set(rows) == {c["id"] for c in SIX}
    madrid = rows["es-madrid"]
    assert madrid["observed_at"] == "2026-10-29T16:15:00Z"                                  # 17:15 local, UTC+1
    assert len(madrid["days"]) == 3 and madrid["days"][0]["date"] == "2026-10-29"
    assert isinstance(madrid["temp_c"], float) and madrid["days"][0]["tmax_c"] >= madrid["days"][0]["tmin_c"]
    assert rows["gb-london"]["observed_at"] == "2026-10-29T16:15:00Z"                       # Londres ya está en UTC


def test_weather_rows_tolerates_missing_data():
    rows = weather_rows({"current": {}, "daily": {}}, SIX[:1])             # una coordenada: un objeto, no una lista
    assert rows["es-madrid"] == {"observed_at": None, "temp_c": None, "code": None, "wind_ms": None, "gust_ms": None,
                                 "days": []}
    assert weather_rows([], SIX) == {}


def test_country_alerts_from_real_feeds():
    de = country_alerts(load_fixture(PLUGIN_DIR, "meteoalarm_germany_2026-10-29_recorte.json"), NOW)
    assert de["level"] == "yellow" and de["areas"] >= 1 and de["hazards"][0] == {"hazard": "fog", "level": "yellow"}
    fr = country_alerts(load_fixture(PLUGIN_DIR, "meteoalarm_france_2026-10-29_recorte.json"), NOW)
    assert fr == {"level": None, "areas": 0, "hazards": []}                 # solo avisos verdes: sin aviso
    later = country_alerts(load_fixture(PLUGIN_DIR, "meteoalarm_germany_2026-10-29_recorte.json"),
                           datetime(2030, 1, 1, tzinfo=UTC))
    assert later["level"] is None                                           # caducados
    assert country_alerts({"warnings": [{"alert": {"identifier": "x"}}]}, NOW)["level"] is None   # mal formado


def test_one_hazard_appears_once_with_its_highest_level():
    base = load_fixture(PLUGIN_DIR, "meteoalarm_germany_2026-10-29_recorte.json")["warnings"][0]
    orange = copy.deepcopy(base)
    orange["alert"]["identifier"] = "otro"
    for info in orange["alert"]["info"]:                       # una por idioma; el plugin elige una
        for p in info["parameter"]:
            if p["valueName"] == "awareness_level":
                p["value"] = "3; orange; Severe"
    res = country_alerts({"warnings": [base, orange]}, NOW)
    assert res["level"] == "orange" and res["hazards"] == [{"hazard": "fog", "level": "orange"}]


def test_attach_and_highlights():
    rows = weather_rows(load_fixture(PLUGIN_DIR, "open_meteo_lote_6_capitales_2026-10-29.json"), SIX)
    alerts = {"DE": country_alerts(load_fixture(PLUGIN_DIR, "meteoalarm_germany_2026-10-29_recorte.json"), NOW),
              "FR": {"level": None, "areas": 0, "hazards": []}}
    items = attach_alerts(rows, SIX, alerts)
    by_id = {i["id"]: i for i in items}
    assert by_id["de-berlin"]["alert"]["level"] == "yellow" and by_id["es-madrid"]["alert"] is None
    h = highlights(items)
    assert h["hottest"][0]["temp_c"] >= h["coldest"][0]["temp_c"] and len(h["hottest"]) == 3
    assert [a["iso2"] for a in h["alerts"]] == ["DE"]


async def test_ingest_and_routes(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.BATCH_PAUSE_S = 0
    plugin.register(ctx)
    plugin._per_minute = plugin._per_hour = WeightedRateLimiter(10**6)       # sin espera real de cuota
    app = FastAPI()
    for router in ctx.routers:
        app.include_router(router, prefix="/v1/x/europa_plus")
    await plugin.ingest_weather()
    await plugin.ingest_alerts()
    items, warnings = await plugin.items("europa", None)
    # El replay devuelve las 6 ciudades del fixture para cada lote de 50 (435 → 8 lotes de 50 y uno de 35): 9 × 6 filas
    assert len(items) == 54 and warnings and "Faltan datos de 381" in warnings[0]
    # El replay de España lo sirve `meteoalarm`: sin él, ese país queda sin resumen y la pasada sigue
    assert all(i["alert"] is not None for i in items if i["iso2"] in FEEDS and i["iso2"] != "ES")
    # Con alcance «europa» la tarea del Mundo no corre: sin ciudades de fuera
    assert not any(i["region"] == "mundo" for i in items)
    with TestClient(app) as client:
        body = client.get("/v1/x/europa_plus/ciudades", params={"iso2": "fr"}).json()
        assert {i["iso2"] for i in body["data"]} <= {"FR"}
        assert client.get("/v1/x/europa_plus/ciudades", params={"alcance": "luna"}).status_code == 422
        summ = client.get("/v1/x/europa_plus/resumen").json()["data"]
        assert summ["alcance"] == "europa" and summ["cities"] >= 3 and "hottest" in summ
    await ctx.http.aclose()
    ctx.store.close()


async def test_lowering_the_threshold_fills_only_the_new_cities(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    settings = {"alcance": "europa", "min_pop_europa": 150_000, "min_pop_mundo": 750_000, "europa_every_h": 6,
                "mundo_every_h": 12, "avisos_every_h": 2}

    async def fake_settings():
        return settings
    ctx.plugin_settings = fake_settings
    one = load_fixture(PLUGIN_DIR, "open_meteo_lote_6_capitales_2026-10-29.json")[0]
    sizes = []

    async def fake_forecast(chunk, run):                         # una respuesta por coordenada pedida
        sizes.append(len(chunk))
        return [one] * len(chunk)
    plugin._forecast = fake_forecast
    plugin.BATCH_PAUSE_S = 0

    await plugin.ingest_weather()                                # pasada completa: 435 ciudades en 9 lotes
    assert len(await plugin._snapshot("weather:europa")) == 435 and sizes == [50] * 8 + [35]
    sizes.clear()
    await plugin.ingest_weather()                                # no toca y no falta nada: ninguna petición
    assert sizes == []
    settings["min_pop_europa"] = 100_000                         # bajar el umbral: faltan 138 núcleos
    await plugin.ingest_weather()
    assert sizes == [50, 50, 38] and len(await plugin._snapshot("weather:europa")) == 573
    sizes.clear()
    settings["min_pop_europa"] = 300_000                         # subirlo no pide nada y oculta los de menos
    await plugin.ingest_weather()
    items, _ = await plugin.items("europa", None)
    assert sizes == [] and len(items) == 258
    await ctx.http.aclose()
    ctx.store.close()

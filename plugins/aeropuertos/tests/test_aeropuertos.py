import json
from pathlib import Path

import httpx

from dash_core.testing import make_ctx
from dt_plugins.aeropuertos import create_plugin
from dt_plugins.aeropuertos.normalize import join, parse_airports, parse_metar

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURES = PLUGIN_DIR / "fixtures"
AIRPORTS = (FIXTURES / "ourairports_ES_2026-11-01_recorte.csv").read_text(encoding="utf-8")
METAR = json.loads((FIXTURES / "metar_ES_2026-11-01.json").read_text(encoding="utf-8"))


def test_airports_of_spain_with_icao():
    airports = parse_airports(AIRPORTS)
    assert len(airports) == 54 and {a["icao"] for a in airports} >= {"LEMD", "LEBL", "LEVC", "GCFV"}
    valencia = next(a for a in airports if a["icao"] == "LEVC")
    assert valencia["iata"] == "VLC" and valencia["kind"] == "grande" and 30 < valencia["elevation_m"] < 90
    assert parse_airports(AIRPORTS, country="FR") == []


def test_metar_in_si_units_and_variable_wind():
    metars = parse_metar(METAR)
    madrid = metars["LEMD"]
    assert madrid["observed_at"].endswith("Z") and madrid["category"] == "VFR"
    assert madrid["wind_ms"] == round(3 * 0.514444, 1) and madrid["visibility_m"] == round(6 * 1609.344)
    assert any(m["wind_dir_deg"] is None for m in metars.values())            # «VRB» → null, no 0
    assert parse_metar([{"icaoId": "XXXX"}]) == {}                             # sin hora de observación: se descarta


def test_latest_metar_wins_and_join_keeps_silent_stations():
    older = {**METAR[0], "obsTime": METAR[0]["obsTime"] - 1800, "temp": -99}
    assert parse_metar([older, METAR[0]])[METAR[0]["icaoId"]]["temp_c"] == METAR[0]["temp"]
    joined = join(parse_airports(AIRPORTS), parse_metar(METAR[:1]))
    assert sum(1 for a in joined if a["metar"]) == 1 and len(joined) == 54


async def test_replay_ingests_airports_and_metar(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.update_directory()
    await plugin.update_metar()
    snap = await ctx.store.get_snapshot("aeropuertos", "metar")
    items = snap["data"]["items"]
    assert len(items) == 54 and sum(1 for i in items if i["metar"]) >= 40
    await ctx.http.aclose()
    ctx.store.close()


async def test_no_content_is_not_an_error(tmp_path):
    def handler(request):
        if request.url.host == "aviationweather.gov":
            return httpx.Response(204)
        return httpx.Response(200, text=AIRPORTS)
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(handler))
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.update_metar()                       # también trae el directorio si aún no está
    items = (await ctx.store.get_snapshot("aeropuertos", "metar"))["data"]["items"]
    assert len(items) == 54 and not any(i["metar"] for i in items)
    await ctx.http.aclose()
    ctx.store.close()

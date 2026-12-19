import json
from pathlib import Path

from dash_core.testing import make_ctx
from dt_plugins.meteogalicia import create_plugin
from dt_plugins.meteogalicia.normalize import normalize_observations, parse_stations

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURES = PLUGIN_DIR / "fixtures"
STATIONS = json.loads((FIXTURES / "estaciones_2026-11-01.json").read_text(encoding="utf-8"))
HOURLY = json.loads((FIXTURES / "ultimos_horarios_2026-11-01_recorte.json").read_text(encoding="utf-8"))


def test_stations_have_coordinates():
    stations = parse_stations(STATIONS)
    assert len(stations) > 100 and stations[10045]["name"] == "Mabegondo"
    assert stations[10045]["site_key"] == "s:meteogalicia:10045" and 42 < stations[10045]["lat"] < 44
    assert parse_stations({"listaEstacionsMeteo": [{"idEstacion": 1, "lat": None, "lon": 1}]}) == {}


def test_observations_skip_missing_values():
    obs, latest = normalize_observations(HOURLY, parse_stations(STATIONS))
    assert obs and all(o.value != -9999.0 for o in obs) and all(o.observed_at.endswith("Z") for o in obs)
    assert {o.variable for o in obs} <= {"temperature_2m", "temperature_2m_max_1h", "temperature_2m_min_1h",
                                         "relative_humidity_2m", "precipitation", "surface_pressure", "pressure_msl",
                                         "wind_direction_10m", "wind_gusts_10m", "sunshine_h"}
    mabegondo = latest["10045"]
    assert mabegondo["last"] == "2026-11-01T18:00:00Z" and "temperature_2m" in mabegondo["values"]


def test_doubtful_validation_code_is_flagged():
    payload = {"listHorarios": [{"idEstacion": 10045, "listaInstantes": [{"instanteLecturaUTC": "2026-11-01T18:00:00",
               "listaMedidas": [{"codigoParametro": "TA_AVG_1.5m", "lnCodigoValidacion": 5, "valor": 12.5}]}]}]}
    [o], _ = normalize_observations(payload, parse_stations(STATIONS))
    assert o.quality == "doubtful" and o.value == 12.5


def test_unknown_station_is_ignored():
    assert normalize_observations(HOURLY, {})[0] == []


async def test_replay_ingests_and_reuses_station_list(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.ingest()
    latest = (await ctx.store.get_snapshot("meteogalicia", "latest"))["data"]
    assert len(latest) == 12
    await plugin.ingest()                                  # segunda pasada: el listado sale de la caché
    await ctx.http.aclose()
    ctx.store.close()

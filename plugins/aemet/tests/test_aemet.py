from conftest import fixture_json
from dt_plugins.aemet.normalize import normalize_observations


def test_normalize_synthetic_fixture():
    # Fixture SINTÉTICA con los campos documentados de AEMET (sustituir por una real al tener key)
    obs, stations = normalize_observations(fixture_json("aemet/fixtures/SINTETICA_observacion_convencional.json"))
    assert set(stations) == {"3195", "8416Y", "XXXX"}
    retiro = {o.variable: o.value for o in obs if o.site_key == "s:aemet:3195"}
    assert retiro["temperature_2m"] == 11.2 and retiro["pressure_msl"] == 1013.4 and retiro["wind_gusts_10m"] == 2.4
    assert all(o.observed_at == "2026-10-19T20:00:00Z" and o.kind == "measured" for o in obs)
    assert not [o for o in obs if o.site_key == "s:aemet:XXXX"]


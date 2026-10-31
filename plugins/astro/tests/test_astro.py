from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from skyfield.api import load_file

from dash_core.testing import load_fixture, make_app, make_registry, make_settings
from dt_plugins.astro import calc

PLUGIN_DIR = Path(__file__).parents[1]
EXCERPT = PLUGIN_DIR / "fixtures" / "de421_extracto_2026_2027.bsp"


@pytest.fixture(scope="module")
def eph():
    e = load_file(str(EXCERPT))
    yield e
    e.close()


def _iss() -> dict:
    lines = load_fixture(PLUGIN_DIR, "celestrak_stations_2026-10-19.3le").splitlines()
    return {"name": lines[0].strip(), "norad": 25544, "line1": lines[1].strip(), "line2": lines[2].strip()}


def test_madrid_sun_twilight_and_moon(eph):
    d = calc.sun_moon(eph, 40.4168, -3.7038, date(2026, 10, 20), "Europe/Madrid")
    assert d["sun"]["rise"].startswith("2026-10-20T06:3") and d["sun"]["set"].startswith("2026-10-20T17:2")
    assert 10.5 * 3600 < d["sun"]["day_length_s"] < 11.3 * 3600
    tw = d["twilight"]
    assert tw["astronomical_dawn"] < tw["nautical_dawn"] < tw["civil_dawn"] < d["sun"]["rise"]
    assert d["sun"]["set"] < tw["civil_dusk"] < tw["nautical_dusk"] < tw["astronomical_dusk"]
    assert d["moon"]["phase"] == "gibosa creciente" and 0.5 < d["moon"]["illuminated"] < 0.8


def test_polar_night_and_next_phases(eph):
    svalbard = calc.sun_moon(eph, 78.22, 15.65, date(2026, 12, 21), "UTC")
    assert svalbard["sun"]["rise"] is None and svalbard["sun"]["polar"] == "noche"
    phases = calc.next_moon_phases(eph, datetime(2026, 10, 20, tzinfo=UTC))
    assert phases[0] == {"at": phases[0]["at"], "phase": "luna llena"} and phases[0]["at"].startswith("2026-10-26")
    assert [p["phase"] for p in phases[:4]] == ["luna llena", "cuarto menguante", "luna nueva", "cuarto creciente"]


def test_iss_passes_over_madrid(eph):
    passes = calc.passes(eph, _iss(), 40.4168, -3.7038, datetime(2026, 10, 20, tzinfo=UTC), 24)
    assert passes and all(p["rise"] < p["culmination"] < p["set"] for p in passes)
    assert all(10 <= p["max_elevation_deg"] <= 90 for p in passes)
    dawn = next(p for p in passes if p["rise"].startswith("2026-10-20T05:1"))
    assert dawn["visible"] is True                          # antes del alba, con la ISS al sol
    assert any(not p["visible"] for p in passes)            # los de pleno día no se ven


def test_routes_with_replay_ephemeris(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent, disabled_plugins=[])
    registry = make_registry(settings)
    assert registry.plugins["astro"].status == "loaded"
    tasks = {t.name: t for t in registry.tasks()}
    with TestClient(make_app(settings, registry)) as client:
        assert client.get("/v1/x/astro/sun-moon", params={"lat": 40.4, "lon": -3.7}).status_code == 503
        client.portal.call(tasks["astro.ephemeris"].fn)          # el replay sirve el extracto 2026–2027
        assert (settings.data_dir / "astro" / "de421.bsp").is_file()
        r = client.get("/v1/x/astro/sun-moon", params={"lat": 40.4168, "lon": -3.7038, "tz": "Europe/Madrid",
                                                       "date": "2026-10-20", "days": 2})
        assert r.status_code == 200, r.text
        body = r.json()["data"]
        assert [d["date"] for d in body["days"]] == ["2026-10-20", "2026-10-21"] and body["moon_phases"]
        assert client.get("/v1/x/astro/sun-moon", params={"lat": 1, "lon": 1, "tz": "Marte/Olimpo"}).status_code == 400
        assert client.get("/v1/x/astro/sun-moon").status_code == 400
        # Sin TLE en caché (celestrak no ha descargado): 503 controlado
        assert client.get("/v1/x/astro/passes", params={"lat": 40.4, "lon": -3.7}).status_code == 503
        client.portal.call(tasks["celestrak.prefetch"].fn)
        now = client.get("/v1/x/astro/sky-now", params={"lat": 40.4168, "lon": -3.7038})
        assert now.status_code == 200, now.text
        sky = now.json()["data"]
        assert -90 <= sky["sun"]["elevation_deg"] <= 90 and sky["satellite"]["norad"] == 25544
        assert client.get("/v1/x/astro/sky-now").status_code == 400
        p = client.get("/v1/x/astro/passes", params={"lat": 40.4168, "lon": -3.7038, "hours": 24})
        assert p.status_code == 200 and all(x["norad"] == 25544 for x in p.json()["data"])


def test_sky_now_positions(eph):
    noon = datetime(2026, 10, 20, 11, 45, tzinfo=UTC)           # mediodía solar en Madrid: el Sol al sur y alto
    sky = calc.sky_now(eph, 40.4168, -3.7038, noon, _iss())
    assert sky["at"] == "2026-10-20T11:45:00Z"
    assert 170 < sky["sun"]["azimuth_deg"] < 190 and 30 < sky["sun"]["elevation_deg"] < 40
    assert 0 <= sky["moon"]["illumination_pct"] <= 100 and -90 <= sky["moon"]["elevation_deg"] <= 90
    sat = sky["satellite"]
    assert sat["norad"] == 25544 and 0 <= sat["azimuth_deg"] < 360 and sat["distance_km"] > 300
    midnight = calc.sky_now(eph, 40.4168, -3.7038, datetime(2026, 10, 20, 23, 45, tzinfo=UTC))
    assert midnight["sun"]["elevation_deg"] < -30 and midnight["satellite"] is None

"""Parte del día (/v1/digest, plan paso 9.1)."""

from datetime import timedelta

from fastapi.testclient import TestClient

from dash_api.routes.digest import day_text
from dash_core.store.models import Alert, Forecast
from dash_core.testing import make_app, make_registry, make_settings
from dash_core.timeutil import iso, utcnow

C_KMH = {"temperature": "c", "wind": "kmh"}


def test_day_text():
    dry = {"max": 24.6, "min": 14.2, "rain": 0, "gust": 5, "weather_code": 1}
    assert day_text(dry, [], C_KMH) == "Casi despejado, máxima de 25 °C y mínima de 14 °C, sin lluvia."
    wet = {"max": 18, "min": 12, "rain": 23.4, "gust": 20, "weather_code": 63}
    assert day_text(wet, ["15", "16", "18"], C_KMH) == \
        "Con lluvia, máxima de 18 °C y mínima de 12 °C, lluvia de 23 mm (15–18 h), rachas de hasta 72 km/h."
    assert "64 °F" in day_text({"max": 18, "min": 12, "rain": 0}, [], {"temperature": "f", "wind": "kn"})


def test_digest_route(tmp_path):
    empty = tmp_path / "plugins"
    empty.mkdir()
    settings = make_settings(tmp_path, plugins_dir=empty)
    registry = make_registry(settings)
    now = utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    with TestClient(make_app(settings, registry)) as c:
        loc = c.post("/v1/locations", json={"name": "Valencia", "lat": 39.47, "lon": -0.38,
                                            "timezone": "UTC"}).json()["data"]
        rows = [Forecast("open-meteo", "best_match", loc["site_key"], v, "daily", iso(now),
                         iso(today + timedelta(days=d)), x)
                for d in (0, 1) for v, x in (("temperature_2m_max", 26.0), ("temperature_2m_min", 15.0),
                                             ("precipitation_sum", 0.0), ("wind_gusts_10m_max", 6.0),
                                             ("weather_code", 0.0))]
        c.portal.call(registry.store.upsert_forecast_issue, rows)
        c.portal.call(registry.store.upsert_alerts, [Alert(
            "saih", "poyo", "Caudal en umbral naranja", "severe", iso(now - timedelta(minutes=5)),
            iso(now + timedelta(minutes=25)), level="orange", hazard="flood", headline="Rambla del Poyo en naranja",
            areas=[{"name": "Valencia", "geocodes": {"location_id": loc["id"]}}])])
        d = c.get("/v1/digest").json()["data"]
        assert d["time"] == "08:00" and d["enabled"] is True
        (v,) = d["locations"]
        assert v["today"]["max"] == 26.0 and v["lines"][0].startswith("Hoy en Valencia: Despejado, máxima de 26 °C")
        assert "Rambla del Poyo en naranja (naranja)" in v["lines"][1]
        assert v["lines"][2].startswith("Mañana:")
        assert d["world"].startswith("España y mundo: 1 aviso oficial naranja o rojo vigente")
        bad = c.put("/v1/prefs", json={"panel": {"digest_time": "25:00"}})
        assert bad.status_code == 400

"""Resumen del Panel en una llamada: /v1/weather/summary con ETag."""

from datetime import timedelta

from fastapi.testclient import TestClient

from dash_core.store.models import Forecast
from dash_core.testing import make_app, make_registry, make_settings
from dash_core.timeutil import iso, utcnow


def test_weather_summary_etag(tmp_path):
    empty = tmp_path / "plugins"
    empty.mkdir()
    settings = make_settings(tmp_path, plugins_dir=empty)
    registry = make_registry(settings)
    now = utcnow().replace(minute=0, second=0, microsecond=0)
    with TestClient(make_app(settings, registry)) as c:
        loc = c.post("/v1/locations", json={"name": "Valencia", "lat": 39.47, "lon": -0.38}).json()["data"]
        c.portal.call(registry.store.upsert_forecast_issue, [
            Forecast("open-meteo", "best_match", loc["site_key"], "temperature_2m", "hourly", iso(now),
                     iso(now + timedelta(hours=h)), 20.0 + h) for h in range(3)])
        r = c.get("/v1/weather/summary", params={"location_id": loc["id"]})
        assert r.status_code == 200 and r.headers["etag"]
        d = r.json()["data"]
        assert [p[1] for p in d["hourly"]["best_match"]["series"]["temperature_2m"]] == [20.0, 21.0, 22.0]
        assert set(d) == {"location", "current", "hourly", "daily"}
        again = c.get("/v1/weather/summary", params={"location_id": loc["id"]},
                      headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304 and not again.content
        assert c.get("/v1/weather/summary", params={"location_id": "nope"}).status_code == 404

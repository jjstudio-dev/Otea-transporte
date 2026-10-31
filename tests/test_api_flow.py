"""Flujo completo: plugins reales + APIs externas simuladas con fixtures reales."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

# Instante en que se capturaron las fixtures de previsión (fc_ifs.json cubre el 19 y el 20 de octubre de 2026)
FIXTURE_NOW = datetime(2026, 10, 19, 12, tzinfo=UTC)

TASKS = ["usgs-eq.day_m25", "emsc-eq.iberia_48h", "eonet.open", "gdacs.tc", "gdacs.vo", "swpc.kp_3h",
         "swpc.kp_1m", "adsb-lol.poll", "celestrak.prefetch", "open-meteo.current", "open-meteo.air_quality"]


def run_tasks(client, app, names):
    tasks = {t.name: t for t in app.state.registry.tasks()}
    for name in names:
        client.portal.call(tasks[name].fn)


def test_full_flow(full_app, monkeypatch):
    monkeypatch.setattr("dash_api.routes.data.utcnow", lambda: FIXTURE_NOW)
    app = full_app
    om = app.state.registry.plugins["open-meteo"].plugin
    om.BLOCK_PAUSE_S = 0
    om._per_minute.limit = om._per_hour.limit = 1e9      # sin esperas reales en el test
    with TestClient(app) as client:
        plugins = {p["id"]: p["status"] for p in client.get("/v1/plugins").json()["data"]}
        assert plugins["open-meteo"] == "loaded" and plugins["usgs-eq"] == "loaded"
        assert plugins["aemet"] == "needs_key"
        expected = {"gibs", "eumetview", "basemaps", "adsb-lol", "celestrak", "gdacs", "eonet", "swpc", "emsc-eq"}
        assert expected <= set(plugins)
        assert client.get("/v1/ready").json()["data"]["ready"] is True

        # Geocodificación y alta de ubicación -> relleno histórico + previsión (vía bus)
        geo = client.get("/v1/geocode", params={"q": "Valencia"}).json()
        v = geo["data"][0]
        assert v["name"] == "Valencia" and v["timezone"] == "Europe/Madrid"
        loc = client.post("/v1/locations", json={k: v[k] for k in ("name", "lat", "lon", "country", "admin1",
                                                                       "timezone")}).json()["data"]
        client.portal.call(app.state.bus.drain)
        lid = loc["id"]

        fc = client.get("/v1/weather/forecast", params={"location_id": lid, "variables": "temperature_2m,precipitation",
                                                         "hours": 384}).json()["data"]
        assert list(fc["models"]) == ["ecmwf_ifs025"]                 # el resto: "No data" -> sin cobertura
        assert fc["models"]["ecmwf_ifs025"]["series"]["temperature_2m"]
        daily = client.get("/v1/weather/forecast", params={"location_id": lid, "resolution": "daily", "hours": 384}
                           ).json()["data"]
        assert daily["models"]["ecmwf_ifs025"]["series"]["temperature_2m_max"]

        hist = client.get("/v1/history/series", params={"location_id": lid, "variable": "temperature_2m_max"}).json()
        assert hist["data"]["points"][0] == ["1940-01-01T00:00:00Z", 10.8]
        hourly = client.get("/v1/history/series", params={"location_id": lid, "variable": "temperature_2m",
                                                          "agg": "day", "stat": "max"}).json()
        assert hourly["meta"]["total_count"] >= 1
        comp = client.get("/v1/history/compare", params={"location_id": lid, "variable": "temperature_2m_max",
                                                         "years": "1940", "normal": "1940-1940"}).json()["data"]
        jan1 = comp["years"]["1940"][0]
        assert jan1 == ["01-01", 10.8] and comp["normal_band"][0][0] == "01-01"
        variables = client.get("/v1/history/variables", params={"location_id": lid}).json()["data"]
        assert {"temperature_2m_max", "temperature_2m"} <= {o["variable"] for o in variables["observations"]}
        records = client.get("/v1/history/records", params={"location_id": lid}).json()["data"]
        assert records[0]["label"] == "Máxima más alta"
        first_valid = fc["models"]["ecmwf_ifs025"]["series"]["temperature_2m"][0][0]
        evo = client.get("/v1/history/forecast-evolution", params={"location_id": lid, "variable": "temperature_2m",
                                                                   "valid_at": first_valid}).json()["data"]
        assert len(evo["models"]["ecmwf_ifs025"]) == 1

        # Tareas programadas de todas las fuentes
        run_tasks(client, app, TASKS)
        now = client.get("/v1/weather/current", params={"location_id": lid}).json()["data"]
        assert now["values"]["temperature_2m"]["value"] == 11.3
        quakes = client.get("/v1/events", params={"types": "earthquake"}).json()
        assert len(quakes["features"]) == 13 and quakes["features"][0]["geometry"]["type"] == "Point"
        near = client.get("/v1/events/near", params={"location_id": lid, "radius_km": 1000, "days": 36500}).json()
        assert near["meta"]["total_count"] >= 2 and all(e["distance_km"] <= 1000 for e in near["data"])
        assert client.get("/v1/events", params={"types": "tropical_cyclone"}).json()["features"]
        timeline = client.get("/v1/events/timeline", params={"bucket": "day"}).json()["data"]
        assert {t["type"] for t in timeline} >= {"earthquake", "storm", "tropical_cyclone"}
        kp = client.get("/v1/series/swpc.kp").json()
        assert kp["meta"]["total_count"] == 12

        planes = client.get("/v1/tracks", params={"type": "aircraft"}).json()["data"]
        assert len(planes["items"]) >= 28
        madrid = client.get("/v1/tracks", params={"type": "aircraft", "bbox": "-6,39,-2,42"}).json()["data"]["items"]
        assert madrid and all(39 <= p["lat"] <= 42 for p in madrid)
        some = next(p for p in planes["items"] if p["callsign"])
        detail = client.get(f"/v1/x/adsb-lol/aircraft/{some['id']}").json()["data"]
        assert detail["live"]["id"] == some["id"] and detail["route"]["origin"]["iata_code"] == "MAD"
        assert client.get(f"/v1/tracks/aircraft/{some['id']}").json()["data"]["trail"]
        count = client.get("/v1/series/aircraft.count", params={"region": "es-peninsula"}).json()["data"]
        assert count and count[0]["v"] >= 1
        sats = client.get("/v1/x/celestrak/gp", params={"group": "stations"}).json()
        assert sats["meta"]["total_count"] == 17 and sats["data"][0]["name"] == "ISS (ZARYA)"

        # Capas y proxy de teselas con caché
        layers = {layer["id"]: layer for layer in client.get("/v1/layers").json()["data"]}
        assert {"gibs.bluemarble", "eumetview.geocolour", "base.s2cloudless", "base.pnoa"} <= set(layers)
        assert layers["eumetview.geocolour"]["default_time"].endswith(":00Z")
        t1 = client.get("/v1/tiles/eumetview.geocolour/4/7/6")
        t2 = client.get("/v1/tiles/eumetview.geocolour/4/7/6")
        assert t1.status_code == 200 and t1.headers["content-type"] == "image/png"
        assert (t1.headers["x-cache"], t2.headers["x-cache"]) == ("MISS", "HIT")
        assert client.get("/v1/tiles/gibs.bluemarble/30/0/0").status_code == 204
        assert client.get("/v1/tiles/nope/1/0/0").status_code == 404
        assert client.get("/v1/tiles/eumetview.geocolour/4/7/6", params={"time": "../../etc"}).status_code == 400

        sources = client.get("/v1/sources").json()["data"]
        assert {s["source"] for s in sources["summary"]} >= {"open-meteo", "usgs-eq", "gdacs", "adsb.lol"}
        assert not [s for s in sources["summary"] if s["last_status"] == "failed"]
        assert sources["store"]["observations"] > 0

        assert client.get("/v1/x/aemet/stations").status_code == 404     # sin key: rutas no montadas
        assert client.delete(f"/v1/locations/{lid}").status_code == 200
        assert client.get(f"/v1/locations/{lid}").status_code == 404
    assert not app.state.replay.unmatched, f"peticiones sin fixture de replay: {app.state.replay.unmatched}"


def test_bad_inputs(full_app):
    with TestClient(full_app) as client:
        assert client.get("/v1/events", params={"bbox": "1,2,3"}).json()["error"]["code"] == "INVALID_PARAMETER"
        assert client.get("/v1/events", params={"from": "ayer"}).status_code == 400
        assert client.post("/v1/locations", json={"name": "x", "lat": 100, "lon": 0}).status_code == 400
        assert client.get("/v1/weather/forecast", params={"location_id": "nope"}).status_code == 404
        assert client.get("/v1/history/compare", params={"location_id": "nope", "variable": "x", "years": "a"}
                          ).status_code == 404
        assert client.get("/v1/x/adsb-lol/aircraft/zz!").status_code == 400
        assert client.post("/v1/admin/tasks/x/run").status_code == 409     # planificador apagado en tests

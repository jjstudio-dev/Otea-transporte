from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from dash_core.testing import load_fixture, make_app, make_ctx, make_registry, make_settings
from dt_plugins.meteoalarm import create_plugin, normalize

PLUGIN_DIR = Path(__file__).parents[1]
FEED = "feeds-spain_2026-10-20_recorte.json"


def test_normalize_real_feed():
    alerts, read = normalize(load_fixture(PLUGIN_DIR, FEED))
    assert read == len(alerts) == 60
    a = alerts[0]
    assert a.external_id == "2.49.0.0.724.0.ES.261015090013.610403PRP1161954813"
    assert (a.severity, a.level, a.hazard, a.language) == ("moderate", "yellow", "rain", "es-ES")
    assert a.onset == "2026-10-16T12:00:00Z" and a.expires == "2026-10-16T18:59:59Z"    # +02:00 → UTC
    assert a.areas == [{"name": "Poniente y Almería Capital", "geocodes": {"EMMA_ID": "ES072"}}]
    assert a.headline.startswith("Aviso de lluvias") and a.properties["languages"] == ["en-GB", "es-ES"]
    assert {x.level for x in alerts} <= {"green", "yellow", "orange", "red"}


async def test_fetch_upserts_and_supersedes_missing(tmp_path):
    feed = load_fixture(PLUGIN_DIR, FEED)
    for info in feed["warnings"][0]["alert"]["info"]:
        info["expires"] = "2099-01-01T00:00:00+00:00"           # vigente siempre (el test no depende del día)
    state = {"feed": feed}
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=state["feed"]))
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=transport)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.fetch()
    assert len(await ctx.store.query_alerts(include_inactive=True)) == 60
    first, second = (w["alert"]["identifier"] for w in feed["warnings"][:2])
    state["feed"] = {"warnings": feed["warnings"][2:]}           # los dos primeros desaparecen del feed
    await plugin.fetch()
    statuses = {a["external_id"]: a["status"] for a in await ctx.store.query_alerts(include_inactive=True)}
    assert statuses[first] == "superseded"                      # vigente y retirado
    assert statuses[second] == "actual"                         # ya caducado: no se toca
    runs = await ctx.store.recent_runs(source="meteoalarm")
    assert [r["status"] for r in runs] == ["success", "success"]
    await ctx.http.aclose()
    ctx.store.close()


def test_alerts_route_from_replay(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent, disabled_plugins=[])
    registry = make_registry(settings)
    tasks = {t.name: t for t in registry.tasks()}
    with TestClient(make_app(settings, registry)) as client:
        client.portal.call(tasks["meteoalarm.warnings"].fn)
        body = client.get("/v1/alerts", params={"include_inactive": True, "sources": "meteoalarm"}).json()
        assert body["meta"]["total_count"] == 60 and body["data"]["summary"]["by_hazard"]
        es072 = client.get("/v1/alerts", params={"include_inactive": True, "geocode": "ES072"}).json()["data"]
        assert es072["alerts"] and all(any(z["geocodes"].get("EMMA_ID") == "ES072" for z in a["areas"])
                                       for a in es072["alerts"])
        assert client.get("/v1/alerts", params={"min_severity": "nada"}).status_code == 400


def test_zone_of_uses_the_web_zones():
    from dt_plugins.meteoalarm.zones import zone_of, zones
    assert len(zones()) == 233
    assert zone_of(39.47, -0.376) == "ES247"                 # Valencia: litoral norte de Valencia
    assert zone_of(48.85, 2.35) is None                      # París: fuera de España


async def test_nearby_returns_alerts_of_the_location_zone(tmp_path):
    from datetime import timedelta

    from dash_core.sdk import Alert, iso, utcnow
    ctx = make_ctx(Path(__file__).parents[1], tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    now = utcnow()
    zone = [{"name": "Litoral norte de Valencia", "geocodes": {"EMMA_ID": "ES247"}}]
    await ctx.store.upsert_alerts([
        Alert("meteoalarm", "a1", "Lluvias", "severe", iso(now - timedelta(hours=1)), iso(now + timedelta(hours=6)),
              level="orange", areas=zone),
        Alert("meteoalarm", "a2", "Costeros", "minor", iso(now - timedelta(hours=1)), iso(now + timedelta(hours=6)),
              level="green", areas=zone)])
    vlc = await ctx.store.add_location(name="Valencia", lat=39.47, lon=-0.376)
    mad = await ctx.store.add_location(name="Madrid", lat=40.42, lon=-3.70)
    (item,) = await plugin.nearby([vlc, mad])
    assert item.level == "orange" and item.location_id == vlc["id"] and "Litoral norte de Valencia" in item.title
    assert ctx.capabilities["nearby"] == plugin.nearby
    await ctx.http.aclose()
    ctx.store.close()

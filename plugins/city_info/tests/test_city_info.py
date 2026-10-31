from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dash_core.testing import load_fixture, make_app, make_ctx, make_registry, make_settings
from dt_plugins.city_info import create_plugin
from dt_plugins.city_info.normalize import (
    commons_thumb_url,
    overpass_query,
    place_from_nominatim,
    services,
    wikidata_facts,
    wikidata_query,
    wikipedia_summary,
)

PLUGIN_DIR = Path(__file__).parents[1]
VLC = (39.47, -0.376)


def test_nominatim_place():
    place = place_from_nominatim(load_fixture(PLUGIN_DIR, "nominatim_reverse_valencia_2026-10-21.json"))
    assert place["name"] == "Valencia" and place["wikidata"] == "Q8818" and place["country_code"] == "ES"
    assert place["population"] == 841558 and place["elevation_m"] == 13 and place["wikipedia_title"] == "Valencia"
    assert place["region"] == "Comunidad Valenciana" and place["ine"] == "46250"


def test_wikidata_and_wikipedia():
    facts = wikidata_facts(load_fixture(PLUGIN_DIR, "wikidata_q8818_2026-10-21.json"))
    assert facts["population"] == 840792 and facts["population_date"] == "2025-01-01"
    assert facts["area_km2"] == 134.65 and facts["image_file"].startswith("Vue%20sur%20la%20ville")
    assert commons_thumb_url(facts["image_file"]).endswith("(8277318710%29.jpg?width=480".replace("(", "%28"))
    summary = wikipedia_summary(load_fixture(PLUGIN_DIR, "wikipedia_summary_valencia_2026-10-21.json"))
    assert summary["url"] == "https://es.wikipedia.org/wiki/Valencia" and "Comunidad Valenciana" in summary["extract"]
    assert wikidata_facts({"results": {"bindings": []}}) == {}
    with pytest.raises(ValueError):
        wikidata_query("Q1 } DELETE {")                                  # nada de inyectar SPARQL


def test_services_explain_defibrillators_and_assembly_points():
    out = services(load_fixture(PLUGIN_DIR, "overpass_valencia_2026-10-21.json"), *VLC)
    assert "parada cardíaca" in out["defibrillator"]["help"] and "evacuación" in out["assembly_point"]["help"]
    defibs = out["defibrillator"]["nearest"]
    assert [d["distance_m"] for d in defibs] == sorted(d["distance_m"] for d in defibs)      # siempre los más cercanos
    located = [d for d in defibs if d["where"] or d["address"]]
    assert located, "algún desfibrilador de la fixture dice dónde está (defibrillator:location, planta…)"


def test_services_phone_and_fallback():
    out = services(load_fixture(PLUGIN_DIR, "overpass_valencia_2026-10-21.json"), *VLC)
    assert out["hospital"]["fallback_phone"] == {"number": "061", "label": "Urgencias sanitarias (según comunidad)"}
    assert out["pharmacy"]["fallback_phone"] is None                  # no hay un teléfono general que valga
    with_phone = [i for s in out.values() for i in s["nearest"] if i["phone"]]
    assert with_phone and all(";" not in i["phone"] for i in with_phone)


def test_services_nearest_within_radius():
    out = services(load_fixture(PLUGIN_DIR, "overpass_valencia_2026-10-21.json"), *VLC)
    assert out["pharmacy"]["count"] > 100 and len(out["pharmacy"]["nearest"]) == 3
    near = out["hospital"]["nearest"]
    assert [h["distance_m"] for h in near] == sorted(h["distance_m"] for h in near)
    assert all(h["distance_m"] <= 10500 for h in near) and out["fire_station"]["count"] >= 5
    assert "around:3000,39.47000,-0.37600" in overpass_query(*VLC)


async def test_build_sheet_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.PAUSE_S = 0
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Valencia", lat=VLC[0], lon=VLC[1])
    await plugin.on_location_created(loc)
    snap = await ctx.store.get_snapshot("city-info", loc["id"])
    sheet = snap["data"]
    assert sheet["errors"] == {} and sheet["place"]["population"] == 840792        # Wikidata manda
    assert sheet["wikipedia"]["title"] == "Valencia" and sheet["services"]["hospital"]["count"] > 0
    credit = sheet["place"]["image_credit"]
    assert credit["license"] == "CC BY 2.0" and credit["author"].startswith("Nicolas Vollmer")
    assert credit["page"].startswith("https://commons.wikimedia.org/wiki/File:Vue_sur_la_ville")
    await plugin.refresh_all()                                                      # vigente: no repite
    assert len(await ctx.store.recent_runs(limit=10)) == 1
    await ctx.http.aclose()
    ctx.store.close()


def test_routes_sheet_pending_and_image(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent, disabled_plugins=[])
    registry = make_registry(settings)
    plugin = registry.plugins["city-info"].plugin
    plugin.PAUSE_S = 0
    with TestClient(make_app(settings, registry)) as client:
        store = client.app.state.store
        loc = client.portal.call(partial(store.add_location, name="Valencia", lat=VLC[0], lon=VLC[1]))
        pending = client.get(f"/v1/x/city-info/{loc['id']}").json()
        assert pending["data"]["status"] == "pending"
        assert client.get(f"/v1/x/city-info/{loc['id']}/image").status_code == 404
        client.portal.call(plugin.build, loc)
        body = client.get(f"/v1/x/city-info/{loc['id']}").json()
        assert body["data"]["status"] == "ready" and body["data"]["place"]["name"] == "Valencia"
        assert {n["license"] for n in body["meta"]["license_notices"]} >= {"ODbL 1.0", "CC BY-SA 4.0"}
        img = client.get(f"/v1/x/city-info/{loc['id']}/image")
        assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and len(img.content) > 10000
        assert client.get("/v1/x/city-info/nope").status_code == 404

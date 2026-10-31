from datetime import timedelta
from pathlib import Path

from dash_core.sdk import Alert, iso, utcnow
from dash_core.testing import load_fixture, make_ctx
from dt_plugins.inundables import create_plugin
from dt_plugins.inundables.normalize import gfi_params, parse_gfi, status_text

PLUGIN_DIR = Path(__file__).parents[1]


def test_parse_real_feature_info():
    inside = parse_gfi(load_fixture(PLUGIN_DIR, "gfi_paiporta_q10_2026-10-21.json"))
    assert inside["in_zone"] and inside["zone"].startswith("ES080_ARPS_0022")
    assert inside["info_url"].startswith("https://gis.miteco.gob.es/") and "Júcar" in inside["document"]
    assert parse_gfi(load_fixture(PLUGIN_DIR, "gfi_madrid_q100_2026-10-21.json")) == {
        "in_zone": False, "zone": None, "info_url": None, "document": None}


def test_gfi_params_and_status_text():
    p = gfi_params("Zi_laminas_q100", 40.4168, -3.7038, 25)
    assert p["bbox"] == "-3.71380,40.40680,-3.69380,40.42680" and p["buffer"] == 25 and p["x"] == 50
    assert status_text({"in_zone": {"T10": False, "T100": True}}).endswith("media (100 años)")
    assert "500 m" in status_text({"in_zone": {}, "near_t100_500m": True})
    assert status_text({"in_zone": {}}).startswith("Fuera")


async def test_check_from_replay_and_composite_rule(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    paiporta = await ctx.store.add_location(name="Paiporta", lat=39.4286, lon=-0.4170)
    madrid = await ctx.store.add_location(name="Madrid", lat=40.4168, lon=-3.7038)
    await plugin.check_all()
    p = (await ctx.store.get_snapshot("inundables", paiporta["id"]))["data"]
    m = (await ctx.store.get_snapshot("inundables", madrid["id"]))["data"]
    assert p["in_zone"]["T10"] and p["summary"].startswith("Dentro")
    assert not any(m["in_zone"].values()) and m["summary"].startswith("Fuera")
    assert await plugin.nearby([paiporta, madrid]) == []                  # sin aviso: nada que destacar
    now = utcnow()
    area = [{"name": "Paiporta", "geocodes": {"location_id": paiporta["id"]}}]
    await ctx.store.upsert_alerts([Alert("saih", "poyo", "Caudal en umbral naranja", "severe",
                                         iso(now - timedelta(minutes=5)), iso(now + timedelta(minutes=25)),
                                         level="orange", hazard="flood", areas=area)])
    (item,) = await plugin.nearby([paiporta, madrid])
    assert item.level == "red" and item.location_id == paiporta["id"] and item.family == "agua"
    await ctx.http.aclose()
    ctx.store.close()

"""Mapas base: Esri nítido por defecto, plantillas en el orden {z}/{y}/{x} y replay con teselas reales."""

from pathlib import Path

import httpx

from dash_core.testing import ReplayTransport, load_layers, upstream_url

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def test_esri_is_the_default_sharp_base():
    layers = load_layers(PLUGIN_DIR)
    esri, labels = layers["base.esri"], layers["base.esri_labels"]
    assert esri.default_on and esri.group == "base" and esri.max_zoom == 19
    assert labels.default_on and labels.group == "labels"
    # Esri no permite exportar teselas para uso sin conexión: caché de un día, no de un año
    assert esri.ttl_s <= 86400 and labels.ttl_s <= 86400
    assert "Esri" in esri.attribution and "Esri" in labels.attribution


def test_esri_urls_use_row_then_column():
    layers = load_layers(PLUGIN_DIR)
    assert upstream_url(layers["base.esri"], 3, 4, 3, None).endswith("/World_Imagery/MapServer/tile/3/3/4")
    assert upstream_url(layers["base.esri_labels"], 3, 4, 3, None).endswith(
        "/World_Boundaries_and_Places/MapServer/tile/3/3/4")


def test_replay_serves_the_real_tiles():
    layers = load_layers(PLUGIN_DIR)
    with httpx.Client(transport=ReplayTransport(PLUGIN_DIR.parent)) as client:
        img = client.get(upstream_url(layers["base.esri"], 3, 4, 3, None))
        lab = client.get(upstream_url(layers["base.esri_labels"], 3, 4, 3, None))
    assert img.headers["content-type"] == "image/jpeg" and img.content[:2] == b"\xff\xd8"
    assert lab.headers["content-type"] == "image/png" and lab.content[:4] == b"\x89PNG"


def test_light_map_for_reading_data():
    layers = load_layers(PLUGIN_DIR)
    light, names = layers["base.esri_light"], layers["base.esri_light_labels"]
    # Perfil «Mapa claro» del mapa: base neutra y sus nombres, apagados hasta que se elige el perfil
    assert light.group == "base" and names.group == "labels" and not light.default_on and not names.default_on
    assert light.max_zoom == 16 and light.ttl_s <= 86400 and "Esri" in light.attribution
    assert upstream_url(light, 3, 4, 3, None).endswith("/Canvas/World_Light_Gray_Base/MapServer/tile/3/3/4")
    with httpx.Client(transport=ReplayTransport(PLUGIN_DIR.parent)) as client:
        img = client.get(upstream_url(light, 3, 4, 3, None))
        lab = client.get(upstream_url(names, 3, 4, 3, None))
    assert img.headers["content-type"] == "image/jpeg" and img.content[:2] == b"\xff\xd8"
    assert lab.headers["content-type"] == "image/png" and lab.content[:4] == b"\x89PNG"


def test_imagery_date_picks_the_source_drawn_at_each_level():
    from dash_core.testing import load_fixture
    from dt_plugins.basemaps.normalize import pick_source
    payload = load_fixture(PLUGIN_DIR, "esri_citations_valencia_2026-10-29.json")
    near = pick_source(payload, 17)
    assert near == {"source": "Vivid Advanced", "date": "2025-10-28", "resolution_m": 0.5}
    far = pick_source(payload, 5)
    assert far["source"] == "TerraColor NextGen" and far["date"] is None     # baja resolución: sin fecha
    assert pick_source({"features": []}, 10) is None


async def test_imagery_date_route_uses_replay_and_caches(tmp_path):
    from dash_core.testing import make_ctx
    from dt_plugins.basemaps import create_plugin
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    out = await plugin.imagery_date(39.5, -0.33, 18)
    assert out["image"]["date"] == "2025-10-28" and out["level"] == 18
    again = await plugin.imagery_date(39.5004, -0.3304, 12)  # misma casilla de ~1 km: sin otra petición
    assert again["image"]["source"] == "Vivid Advanced"
    await ctx.http.aclose()
    ctx.store.close()

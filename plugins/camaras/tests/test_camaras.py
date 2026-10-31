from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dash_core.testing import make_app, make_registry, make_settings
from dt_plugins.camaras.adapters import (
    ADAPTERS,
    catalunya,
    dgt,
    euskadi,
    iac_gtc,
    madrid,
    malaga,
    meteogalicia,
    providers,
    valencia,
)
from dt_plugins.camaras.adapters.base import nearest, sniff_image

PLUGIN_DIR = Path(__file__).parents[1]
FIX = PLUGIN_DIR / "fixtures"
XML = (FIX / "dgt_camaras_datex2_v37_2026-10-21_recorte.xml").read_bytes()
CATALOGS = {
    "dgt": (dgt, XML, 30),
    "madrid": (madrid, (FIX / "madrid_CCTV_2026-10-23_recorte.kml").read_bytes(), 12),
    "malaga": (malaga, (FIX / "malaga_camarasTrafico_2026-10-23_recorte.geojson").read_bytes(), 12),
    "catalunya": (catalunya, (FIX / "gencat_sct_cameres_2026-10-29_recorte.xml").read_bytes(), 12),
    "valencia": (valencia, (FIX / "valencia_camaras_trafico_2026-10-29_recorte.json").read_bytes(), 12),
    "euskadi": (euskadi, (FIX / "euskadi_cameras_2026-10-29_recorte.json").read_bytes(), 12),
    "meteogalicia": (meteogalicia, (FIX / "meteogalicia_jsonCamaras_2026-10-23.json").read_bytes(), 34),
}


def test_parse_real_catalog():
    cams = dgt.parse(XML)
    assert len(cams) == 30 and all(c["image_url"].startswith("https://etraffic.dgt.es/") for c in cams)
    assert all(27 < c["lat"] < 44 and -19 < c["lon"] < 5 for c in cams)
    near = nearest(cams, 39.47, -0.38, 60, 6)
    assert len(near) == 6 and near == sorted(near, key=lambda c: c["distance_km"]) and near[0]["distance_km"] < 60
    assert nearest(cams, 43.36, -8.41, 5, 6) == []


@pytest.mark.parametrize("pid", CATALOGS)
def test_adapter_contract(pid):
    mod, content, expected = CATALOGS[pid]
    cams = mod.parse(content)
    assert len(cams) == expected
    ids = [c["id"] for c in cams]
    assert len(set(ids)) == len(ids) and all(i.startswith(f"{pid}:") for i in ids)
    for c in cams:
        assert c["provider"] == pid and c["kind"] == mod.PROVIDER.kind
        if pid == "valencia":
            assert c["image_url"] is None
        else:  # http solo en bizkaimove, declarado en plain_http_hosts
            assert c["image_url"].startswith("https://" if pid != "euskadi" else "http://www.bizkaimove.com/")
        assert c["credit"] and c["license"] and c["link"] and c["title"]
        assert isinstance(c["lat"], float) and isinstance(c["lon"], float)


def test_provider_specifics():
    mad = madrid.parse(CATALOGS["madrid"][1])
    assert mad[0]["image_url"] == "https://informo.madrid.es/cameras/Camara06303.jpg" and "?" not in mad[0]["image_url"]
    assert -4.2 < mad[0]["lon"] < -3.4 and 40.2 < mad[0]["lat"] < 40.7
    mg = meteogalicia.parse(CATALOGS["meteogalicia"][1])
    assert all(c["observed_at"].endswith("Z") for c in mg) and mg[0]["observed_at"] == "2026-10-23T07:41:00Z"
    assert -9.5 < min(c["lon"] for c in mg) and max(c["lat"] for c in mg) < 44


def test_policy_without_open_license_is_off_by_default():
    by_id = {p.id: p for p in providers()}
    assert set(by_id) == set(ADAPTERS)
    off = ("meteogalicia", "sierranevada", "iac_gtc", "catalunya", "valencia", "euskadi")
    assert not any(by_id[i].default_enabled for i in off)
    assert all(p.default_enabled for p in (by_id["dgt"], by_id["madrid"], by_id["malaga"]))
    # En Pages solo van los directorios de enlaces (sin imagen ni vídeo): el resto se decide una a una
    link_only = {"avamet", "cantur", "osm_webcams", "turisme_cv"}
    assert {p.id for p in providers() if p.pages} == link_only
    assert all(by_id[i].default_enabled and by_id[i].kind == "link" for i in link_only)


def test_iac_gtc_fixed_camera_and_real_image():
    import asyncio
    cams = asyncio.run(iac_gtc.fetch(None))
    assert [c["id"] for c in cams] == ["iac_gtc:cenit"] and cams[0]["kind"] == iac_gtc.PROVIDER.kind
    assert 28 < cams[0]["lat"] < 29 and -18.5 < cams[0]["lon"] < -17.5 and cams[0]["image_url"].startswith("https://")
    assert sniff_image((FIX / "iac_gtc_lastzenith_2026-10-29.jpg").read_bytes()) == "image/jpeg"


def test_catalunya_only_sct_and_gif_served_with_real_type():
    cams = catalunya.parse(CATALOGS["catalunya"][1])
    assert "terrassa" not in " ".join(c["image_url"] for c in cams) and 40.5 < min(c["lat"] for c in cams)
    assert all(c["image_url"].startswith("https://mct.gencat.cat/mct2bo/RenderService?sctidcam=") for c in cams)
    assert sniff_image((FIX / "gencat_sct_nc87_2026-10-29.gif").read_bytes()) == "image/gif"


def test_valencia_is_link_only_to_the_official_viewer():
    cams = valencia.parse(CATALOGS["valencia"][1])
    assert all(c["image_url"] is None and c["link"].startswith("https://camaras.valencia.es/") for c in cams)
    assert 39.2 < min(c["lat"] for c in cams) and max(c["lat"] for c in cams) < 39.7


def test_euskadi_utm_conversion_and_only_cameras_with_working_image():
    # Valencia publica la misma cámara en UTM 25830 (x, y) y en WGS84: sirve de referencia independiente
    lat, lon = euskadi.utm30_to_wgs84(727399.74, 4371940.14)
    assert abs(lat - 39.467021) < 1e-4 and abs(lon + 0.356602) < 1e-4
    cams = euskadi.parse(CATALOGS["euskadi"][1])  # el recorte incluye una de Bilbao y una de trafikoa, descartadas
    assert all(42.8 < c["lat"] < 43.5 and -3.4 < c["lon"] < -2.4 for c in cams)
    assert any("Cámara" in c["title"] for c in cams)  # el catálogo viene en ISO-8859-1
    assert sniff_image((FIX / "euskadi_bizkaimove_cam1_2026-10-29.jpg").read_bytes()) == "image/jpeg"


async def test_plain_http_hosts_from_manifest_reach_the_http_client(tmp_path):
    from dash_core.testing import make_ctx
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    for url in ("http://www.bizkaimove.com/camaras/cam1.jpg", "http://mct.gencat.cat/mct2bo/TransitCamera?nom=nc87.gif"):
        assert sniff_image((await ctx.http.get(url)).content) is not None
    with pytest.raises(Exception, match="Esquema no permitido"):  # el resto de hosts del plugin sigue exigiendo https
        await ctx.http.get("http://informo.madrid.es/cameras/Camara06303.jpg")


def test_sniff_image():
    assert sniff_image(b"\xff\xd8\xff\xe0") == "image/jpeg" and sniff_image(b"\x89PNG\r\n\x1a\n..") == "image/png"
    assert sniff_image(b"<html>") is None


def test_routes_and_image_proxy(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent)
    registry = make_registry(settings)
    with TestClient(make_app(settings, registry)) as c:
        loc = c.portal.call(lambda: registry.store.add_location(name="Valencia", lat=39.47, lon=-0.38))
        c.portal.call(registry.plugins["camaras"].plugin.ingest)
        params = {"location_id": loc["id"], "radius_km": 60}
        near = c.get("/v1/x/camaras/cerca", params={**params, "kind": "image"}).json()["data"]
        assert near and near[0]["distance_km"] <= near[-1]["distance_km"] and near[0]["id"].startswith("dgt:")
        img = c.get(f"/v1/x/camaras/{near[0]['id']}/imagen")
        assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content[:2] == b"\xff\xd8"
        legacy = c.get(f"/v1/x/camaras/{near[0]['id'].split(':')[1]}/imagen")  # id antiguo, sin prefijo
        assert legacy.status_code == 200 and legacy.content == img.content
        assert c.get("/v1/x/camaras/nope/imagen").status_code == 404
        todas = c.get("/v1/x/camaras/todas").json()
        assert {x["provider"] for x in todas["data"]} == {"dgt", "madrid", "malaga", "avamet", "cantur",
                                                          "osm_webcams", "turisme_cv"}
        assert todas["meta"]["total_count"] > 30 + 12 + 12 + 400
        only_links = c.get("/v1/x/camaras/cerca", params={**params, "kind": "link"}).json()
        assert only_links["data"] and {x["kind"] for x in only_links["data"]} == {"link"}
        assert any(x["provider"] == "avamet" for x in only_links["data"])
        assert {n["text"] for n in todas["meta"]["license_notices"]} >= {x["credit"] for x in todas["data"]}
        solo = c.get("/v1/x/camaras/todas", params={"provider": "madrid"}).json()["data"]
        assert len(solo) == 12
        # Madrid sirve el JPG como text/html: el proxy lo devuelve con el tipo real
        mad = c.get(f"/v1/x/camaras/{solo[0]['id']}/imagen")
        assert mad.status_code == 200 and mad.headers["content-type"] == "image/jpeg"
        # los desactivados no aparecen ni sirven imagen
        assert c.get("/v1/x/camaras/meteogalicia:Ribadeoporto/imagen").status_code == 404
        listing = {p["id"]: p for p in c.get("/v1/x/camaras/proveedores").json()["data"]}
        assert listing["dgt"]["enabled"] and listing["dgt"]["cameras"] == 30 and not listing["meteogalicia"]["enabled"]

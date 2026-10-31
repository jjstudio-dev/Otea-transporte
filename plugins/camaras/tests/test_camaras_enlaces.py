"""Proveedores de solo enlace con directorio propio (Turisme CV, OpenStreetMap, AVAMET): parseo, datos y licencias."""

import asyncio
import json
from pathlib import Path

from dt_plugins.camaras.adapters import avamet, cantur, osm_webcams, turisme_cv
from dt_plugins.camaras.adapters.base import LINK, nearest

PLUGIN_DIR = Path(__file__).parents[1]
FIX = PLUGIN_DIR / "fixtures"
DATA = PLUGIN_DIR / "data"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_turisme_sitemap_title_and_kind():
    urls = turisme_cv.parse_sitemap(read("turisme_cv_sitemap_2026-10-29.xml"))
    assert len(urls) == 12 and all("/webcams/" in u for u in urls) and urls == sorted(set(urls))
    assert turisme_cv.parse_title(read("turisme_cv_alicante_puerto_2026-10-29.html")) == "Alicante Puerto"
    assert turisme_cv.kind_of("alicante-puerto", "Alicante Puerto") == "puerto"
    assert turisme_cv.kind_of("altea-maritimo", "Altea Marítimo") == "puerto"
    assert turisme_cv.kind_of("elx-la-marina", "Elx La Marina") == "playa"
    assert turisme_cv.kind_of("utiel-virgen-del-remedio", "UTIEL") == "ciudad"


def test_turisme_coords_come_from_the_page_and_are_validated():
    assert turisme_cv.parse_coords(read("turisme_cv_alicante_puerto_2026-10-29.html")) == (38.34393, -0.479107)
    assert turisme_cv.parse_coords('<input id="coordX" value="null"><input id="coordY" value="null">') is None
    swapped = '<input id="coordX" value="39.4"><input id="coordY" value="-0.3">'
    assert turisme_cv.parse_coords(swapped) is None
    assert turisme_cv.parse_coords("sin coordenadas") is None


def test_cantur_listing_title_and_directory():
    assert cantur.parse_listing(read("cantur_webcams_2026-10-29_recorte.html")) == [
        "abra-de-pas", "calgosa", "el-chivo2", "fuente-de", "sierra-del-hijar", "tres-mares"]
    assert cantur.parse_title(read("cantur_fuente_de_2026-10-29_recorte.html")) == "Fuente Dé"
    cams = asyncio.run(cantur.fetch())
    assert all(42.9 < c["lat"] < 43.5 and -5 < c["lon"] < -3.8 and c["category"] == "montaña" for c in cams)


def test_osm_keeps_public_views_and_drops_traffic():
    els = json.loads(read("overpass_webcams_es_2026-10-29.json"))["elements"]
    got = osm_webcams.from_osm(els)
    by_host = {c["host"]: c for c in got}
    # sin Madrid, DGT ni Granada
    assert set(by_host) == {"webcam.nl", "youtube.com", "seemallorca.com", "skylinewebcams.com"}
    assert by_host["webcam.nl"]["kind"] == "playa" and by_host["youtube.com"]["kind"] == "aeropuerto"
    assert by_host["seemallorca.com"]["kind"] == "puerto" and all(c["source"] == "osm" for c in got)
    assert all(c["id"].startswith("osm-") and c["url"].startswith("http") for c in got)


def test_avamet_directory_and_station_page():
    rows = avamet.parse_directory(read("avamet_webcams_2026-10-29.html"))
    assert [r["id"] for r in rows] == ["c01m038e01", "c03m089e08", "c03m093e04", "c03m093e05", "c03m093e07"]
    assert (rows[0]["name"], rows[0]["altitude_m"], rows[0]["comarca"], rows[0]["webcams"]) == (
        "Castellfort", 1181, "els Ports", 4)
    assert rows[1]["name"] == "Peníscola · Serra d'Irta/el Pebret" and rows[1]["altitude_m"] == 8
    assert all("<" not in r["name"] and "&" not in r["name"] for r in rows)
    got = avamet.parse_station_page(read("SINTETICA_avamet_estacion.html"))
    assert got == {"lat": 40.0, "lon": -1.5, "altitude_m": 100}
    assert avamet.parse_station_page("<html>sin coordenadas</html>") is None


def test_shipped_directories_become_link_cameras():
    for mod, expected in ((turisme_cv, 61), (osm_webcams, 50), (avamet, 300), (cantur, 6)):
        cams = asyncio.run(mod.fetch())
        ids = [c["id"] for c in cams]
        assert len(cams) >= expected and len(set(ids)) == len(ids)
        assert all(i.startswith(f"{mod.PROVIDER.id}:") for i in ids)
        for c in cams:
            assert c["kind"] == LINK and c["image_url"] is None and c["link"].startswith("http") and c["category"]
            assert 27 < c["lat"] < 44.5 and -19 < c["lon"] < 5 and c["credit"] and c["license"]
        assert mod.PROVIDER.default_enabled and mod.PROVIDER.pages and mod.PROVIDER.hosts == ()
    osm = json.loads((DATA / "osm_webcams.json").read_text(encoding="utf-8"))
    assert osm["license"] == "ODbL 1.0" and all("informo.madrid.es" not in c["url"] for c in osm["cameras"])
    assert {c["category"] for c in asyncio.run(turisme_cv.fetch())} == {"puerto", "playa", "ciudad"}


def test_avamet_links_and_nearest():
    cams = asyncio.run(avamet.fetch())
    castellfort = next(c for c in cams if c["id"] == "avamet:c01m038e01")
    assert castellfort["link"].endswith("mx-webcam.php?id=c01m038e01")
    assert castellfort["station_url"].endswith("mxo_i.php?id=c01m038e01")
    assert castellfort["category"] == "tiempo" and "CC BY-NC-ND" in castellfort["license"]
    near = nearest(cams, 40.5, -0.19, 30, 3)
    assert near[0]["id"] == "avamet:c01m038e01" and near[0]["distance_km"] < 1

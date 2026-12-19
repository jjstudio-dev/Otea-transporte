"""Vistas web por edición: menús, vistas nuevas (Alertas, Transporte), acceso rápido de capas y datos de la portada."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web" / "static"
sys.path.insert(0, str(ROOT / "tools"))

import export_static  # noqa: E402

V2_PAGES = ("v2/index.html", "v2/mapa.html", "v2/emergencia.html", "v2/transporte.html", "v2/alertas.html")
EDITIONS = ("global", "tiempo", "alertas", "transporte")


def _text(rel: str) -> str:
    return (WEB / rel).read_text(encoding="utf-8")


def _edition_js() -> str:
    return _text("pages/edition.js")


@pytest.mark.parametrize("page", V2_PAGES)
def test_every_view_links_alerts_and_transport(page):
    html = _text(page)
    assert "alertas.html" in html and "transporte.html" in html


def test_nav_targets_exist():
    """Todo destino de la tabla de secciones es un fichero de v2/ o una ancla de la vista general."""
    js = _edition_js()
    block = re.search(r"const SECTIONS = \{(.*?)\n  \};", js, re.S).group(1)
    targets = re.findall(r'to: "([^"]+)"', block)
    assert len(targets) >= 12
    for t in targets:
        if t.startswith("#"):
            continue
        assert (WEB / "v2" / t).is_file(), t


def test_every_edition_menu_uses_known_sections():
    js = _edition_js()
    sections = set(re.findall(r"(\w+): \{ to:", re.search(r"const SECTIONS = \{(.*?)\n  \};", js, re.S).group(1)))
    nav = re.search(r"const NAV = \{(.*?)\n  \};", js, re.S).group(1)
    for ed in EDITIONS:
        line = re.search(rf"\n    {ed}: \[(.*?)\],?(?:\n|$)", nav, re.S).group(1)
        keys = re.findall(r'"(\w+)"', line.replace("label", "").replace("key", ""))
        used = {k for k in keys if k in sections}
        assert used, ed
        # una cadena entre comillas que no sea sección ni etiqueta sería un error de tecleo
        for k in re.findall(r'(?:^|[\[{,]\s*)"(\w+)"', line):
            assert k in sections, (ed, k)


def test_quick_bar_ids_exist():
    """Los botones que una edición pide en la barra rápida existen en el catálogo de map.js."""
    quick_ids = set(re.findall(r'\{ kind: "(?:ov|ly)", id: "([^"]+)"', _text("js/map.js")))
    prof = _text("js/profiles.js")
    block = re.search(r"EDITION_MAP = \{(.*?)\n\};", prof, re.S).group(1)
    wanted = set(re.findall(r'"([\w.-]+\.[\w_]+|events|quakes)"', block))
    wanted -= {"tiempo", "alertas", "transporte", "mia", "riesgos", "trenes", "aviacion"}
    assert wanted, "sin ids"
    assert wanted <= quick_ids, wanted - quick_ids


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
@pytest.mark.parametrize("rel", ["js/alertas.js", "js/transporte.js", "js/map.js", "js/profiles.js",
                                 "js/canvas-clean.js", "pages/home.js", "pages/edition.js"])
def test_scripts_parse(rel):
    out = subprocess.run(["node", "--check", str(WEB / rel)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr


# ---------------------------------------------------------------- datos de la portada
def _site():
    site = export_static.Site(Path("."), "/")
    site.alerts = [
        {"level": "yellow", "event": "Lluvias", "hazard": "rain", "expires": "2026-11-01T18:00:00Z",
         "areas": [{"name": "Zona A", "geocodes": {"EMMA_ID": "ES001"}},
                   {"name": "Zona B", "geocodes": {"EMMA_ID": "ES002"}}]},
        {"level": "yellow", "event": "Lluvias", "expires": "2026-11-01T20:00:00Z",
         "areas": [{"name": "Zona C", "geocodes": {"EMMA_ID": "ES003"}}]},
        {"level": "red", "event": "Viento", "expires": "2026-11-01T12:00:00Z",
         "areas": [{"name": "Zona A", "geocodes": {"EMMA_ID": "ES001"}}]},
        {"level": "green", "event": "Sin riesgo", "areas": []},
    ]
    site.events = [
        {"id": "e1", "geometry": {"type": "Point", "coordinates": [-3.12345, 40.5]},
         "properties": {"type": "earthquake", "magnitude": 4.2, "title": "M4.2",
                        "started_at": "2026-11-01T10:00:00Z", "source": "usgs-eq"}},
        {"id": "e2", "geometry": {"type": "Polygon", "coordinates": []}, "properties": {"type": "flood"}},
    ]
    site.trains = {"updated_at": "2026-11-01T10:00:00Z", "items": [
        {"lat": 40.1, "lon": -3.1, "delay_s": 600, "line": "C1"}, {"lat": 41.0, "lon": 2.0, "delay_s": 0},
        {"lat": 39.0, "lon": -0.4, "cancelled": True, "delay_s": None}]}
    site.train_alerts = [{"class": {"level": "orange"}, "where": "Madrid", "text": "x" * 500, "lat": 40.4, "lon": -3.7},
                         {"text": "sin clase"}]
    return site


def test_live_alerts_group_by_level_and_event():
    cities = {"madrid": {"emma": "ES001"}, "sevilla": {"emma": "ES999"}}
    rows = export_static._live_alerts(_site(), cities)
    assert [r["level"] for r in rows] == ["red", "yellow"]          # el rojo primero; el verde no sale
    yellow = rows[1]
    assert yellow["zones"] == ["Zona A", "Zona B", "Zona C"] and yellow["expires"] == "2026-11-01T20:00:00Z"
    assert rows[0]["cities"] == ["madrid"] and yellow["cities"] == ["madrid"]
    assert "codes" not in yellow


def test_live_events_keep_only_points_and_round():
    ev = export_static._live_events(_site())
    assert len(ev) == 1 and ev[0]["lon"] == -3.123 and ev[0]["mag"] == 4.2 and ev[0]["type"] == "earthquake"


def test_live_trains_summary():
    out = export_static._live_trains(_site())
    t = out["trains"]
    assert (t["total"], t["late"], t["cancelled"]) == (3, 2, 1) and len(t["items"]) == 2
    assert len(out["train_alerts"]) == 1 and len(out["train_alerts"][0]["text"]) == 200


def test_home_has_satellite_base_and_back_button():
    assert (WEB / "pages" / "sat" / "peninsula.jpg").is_file() and (WEB / "pages" / "sat" / "canarias.jpg").is_file()
    home = _text("pages/home.js")
    assert "pages/sat/peninsula.jpg" in home
    assert re.search(r'WORLD_EDITIONS = new Set\(\[[^\]]*\]\)', home).group(0).count('"tiempo"') == 0
    assert "homeButton" in _edition_js()

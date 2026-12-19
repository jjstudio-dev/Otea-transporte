"""Coherencia de la navegación de la web: ningún enlace interno roto y ninguna página sin salida."""

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).parents[1] / "apps/web/static"
PAGES = sorted(p for p in STATIC.rglob("*.html") if "vendor" not in p.parts)
LINK = re.compile(r"""\b(?:href|src)=["']([^"']+)["']""")
BASE = re.compile(r"""<base\s+href=["']([^"']+)["']""")
SKIP = ("http:", "https:", "mailto:", "javascript:", "data:", "#", "{", "tel:")
API = ("/v1/", "/docs", "/openapi", "/redoc", "/health")
GENERATED = ("clasica/",)          # el exportador mueve la V1 a clasica/


def _target(page: Path, href: str, base: str | None) -> Path | None:
    href = href.split("#")[0].split("?")[0]
    if not href or href.startswith(SKIP) or href.startswith(API) or href in GENERATED or "${" in href or "{{" in href:
        return None
    if href.startswith("/"):
        return STATIC / href.lstrip("/")
    # pages/index.html sale como portada en la raíz del sitio: sus enlaces cuentan desde allí
    root = STATIC / base.strip("/") if base else STATIC if page == STATIC / "pages/index.html" else page.parent
    return root / href


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.relative_to(STATIC).as_posix())
def test_internal_links_resolve(page: Path):
    text = page.read_text(encoding="utf-8")
    base = (BASE.search(text) or [None, None])[1]
    broken = []
    for href in LINK.findall(text):
        target = _target(page, href, base)
        if target is None:
            continue
        if target.is_dir():
            target = target / "index.html"
        if not target.exists():
            broken.append(href)
    assert not broken, f"{page.relative_to(STATIC)}: enlaces rotos {broken}"


def test_suite_pages_share_the_same_sections():
    """Las vistas v2 con cabecera de la suite ofrecen las mismas diez secciones, en el mismo orden."""
    heads = {}
    for p in (STATIC / "v2").glob("*.html"):
        html = p.read_text(encoding="utf-8")
        m = re.search(r'<header class="[^"]*suite-header[^"]*">.*?<nav[^>]*>(.*?)</nav>', html, re.S)
        if m:
            heads[p.name] = re.findall(r">([^<]+)</a>", m.group(1))
    assert {"alertas.html", "emergencia.html", "mapa.html", "transporte.html"} <= set(heads)
    assert len({tuple(v) for v in heads.values()}) == 1, heads


def test_every_page_without_suite_menu_gets_a_way_back():
    """La vista clásica no lleva menú de la suite: la edición le pone una barra flotante (edition.js)."""
    js = (STATIC / "pages/edition.js").read_text(encoding="utf-8")
    assert "function floatingNav" in js and "floatingNav(ed)" in js


def test_hidden_quick_buttons_are_not_drawn():
    """Un botón de capa sin plugin queda con `hidden`: el CSS no puede volver a mostrarlo."""
    css = (STATIC / "css/map.css").read_text(encoding="utf-8")
    assert re.search(r"#quickBar button\[hidden\]\s*\{\s*display:\s*none", css)

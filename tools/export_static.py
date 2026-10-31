"""Exporta la web y las respuestas de /v1 a un sitio estático (edición Pages de Otea).

Uso: python tools/export_static.py --out site      (con los mismos DT_* que pages_run.py)

Resultado (se publica tal cual en GitHub Pages, bajo `site.base` de infrastructure/pages/pages.yaml):
- La web de apps/web/static. La V2 (`v2/`) es la interfaz principal, la V1 está en `clasica/` y la portada
  (`index.html`) es la de las comunidades (apps/web/static/pages/).
- `v1data/`: una respuesta por petición, con `_index.json` (petición canónica → fichero, estado y tipo). El
  service worker de Pages (pages/sw-core.js) responde con ellas a las peticiones de la web a /v1, igual que el
  servidor. La petición canónica es la ruta con los parámetros ordenados y sin los volátiles
  (pages/static-keys.json): `from`, `limit`… se filtran en el navegador.
- `v1/plugins/<id>/web/`: la parte web de cada plugin activo.
- `static.json`: modo, fecha, base, comunidades y ciudades (con su id de lugar).
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).parent))
from pages_common import PAGES_DIR, ROOT, load_cities, load_config  # noqa: E402

WEB = ROOT / "apps" / "web" / "static"
KEYS = json.loads((WEB / "pages" / "static-keys.json").read_text(encoding="utf-8"))
DROP = set(KEYS["drop"])

# Peticiones que hace la web (inventario con Playwright de V1 y V2 y de los plugins web). {loc} es el id del
# lugar; {d-30} hace 30 días; {tomorrow12} mañana a las 12 UTC; {year}, el año en curso.
GLOBAL = [
    "/auth/status", "/plugins", "/sources", "/layers", "/keys", "/prefs", "/ready", "/locations",
    "/digest", "/nearby", "/nearby?min_level=yellow&limit=6",
    "/alerts", "/alerts?min_severity=minor", "/alerts?min_severity=moderate",
    "/alerts?sources=meteoalarm&min_severity=moderate",
    "/events?from={d-30}&limit=3000",
    "/events?bbox=-22.25,22.13,8.82,49.46&from={d-30}&limit=1500",
    "/events?types=earthquake&from={d-30}&limit=3000",
    "/events?types=fire,tropical_cyclone,storm,volcano,flood,drought,dust&from={d-30}&limit=3000",
    "/events?sources=nhc&types=tropical_cyclone&from={d-30}",
    "/events/timeline?bucket=day&from={d-30}",
    "/events/timeline?bucket=day&bbox=-22.25,22.13,8.82,49.46&from={d-30}",
    "/series/swpc.kp?from={d-7}",
    *[f"/series/{k}?from={{d-3}}" for k in ("swpc.scale_g", "swpc.scale_s", "swpc.scale_r", "swpc.prob_s1",
                                             "swpc.prob_r1", "swpc.prob_r3")],
    "/x/embalses/resumen", "/x/espacio/resumen", "/x/nieve/estaciones", "/x/saih/estaciones",
    *[f"/x/celestrak/gp?group={g}" for g in ("stations", "visual")],
    *[f"/x/aire/mapa?offset_h={h}" for h in (0, 12, 24, 48, 72)],      # capa de calidad del aire del mapa
    "/x/camaras/todas",                                                # cámaras de solo enlace (Pages: sin imágenes por proxy)
    "/x/fm-emisores/emisores?limit=5000",                              # emisores FM del Ministerio (capa del mapa)
    "/x/meshcore/nodos",                                               # nodos MeshCore de España (edición limitada)
    "/x/ndbc/boyas",                                                   # boyas NOAA (capa del mapa; datos abiertos, sin ubicaciones)
]
PER_CITY = [
    "/weather/summary?location_id={loc}", "/digest?location_id={loc}",
    "/nearby?location_id={loc}", "/nearby?location_id={loc}&limit=20",
    "/nearby?location_id={loc}&min_level=yellow", "/nearby?location_id={loc}&min_level=yellow&limit=100",
    "/events/near?location_id={loc}&radius_km=150&days=7", "/events/near?location_id={loc}&radius_km=150&days=30",
    "/events/near?location_id={loc}&radius_km=150&days=32850",
    "/history/variables?location_id={loc}", "/history/records?location_id={loc}",
    "/history/compare?location_id={loc}&variable=temperature_2m_max&years={year},{year-1}",
    "/history/forecast-evolution?location_id={loc}&variable=temperature_2m&valid_at={tomorrow12}",
    *[f"/history/series?location_id={{loc}}&variable={v}&from=1936-01-01T00:00:00Z&agg={a}&stat={s}"
      for v in ("temperature_2m_max", "temperature_2m_min", "precipitation_sum")
      for a, s in (("month", "avg"), ("year", "avg"), ("day", "avg"))],
    "/weather/forecast?location_id={loc}&models=cams&variables=european_aqi,pm2_5,dust,uv_index,grass_pollen,"
    "olive_pollen&hours=96",
    "/x/city-info/{loc}", "/x/city-info/{loc}/image", "/x/extremos/{loc}", "/x/inundables/{loc}", "/x/mar/{loc}",
    "/x/fm-emisores/emisores?location_id={loc}&radius_km=40&limit=6",
    "/x/camaras/cerca?location_id={loc}&kind=image&limit=6", "/x/camaras/cerca?location_id={loc}&kind=link&limit=6&radius_km=60",
    "/x/nowcast/{loc}", "/x/nhc/approach?location_id={loc}", "/x/saih/cercanas?location_id={loc}",
    "/x/nieve/resumen?location_id={loc}", "/x/astro/sun-moon?location_id={loc}",
    "/x/astro/passes?location_id={loc}&hours=72&visible_only=true",
]


def canonical(url: str) -> str:
    """Petición canónica: ruta sin /v1 y parámetros ordenados sin los volátiles (igual que pages/sw-core.js)."""
    parts = urlsplit(url)
    path = parts.path.removeprefix("/v1") or "/"
    pairs = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in DROP)
    return path + ("?" + "&".join(f"{k}={v}" for k, v in pairs) if pairs else "")


def fill(template: str, now: datetime, loc: str | None = None) -> str:
    def iso(d: datetime) -> str:
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")
    tomorrow12 = (now + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
    out = template.replace("{tomorrow12}", iso(tomorrow12)).replace("{year-1}", str(now.year - 1))
    out = out.replace("{year}", str(now.year))
    out = re.sub(r"\{d-(\d+)\}", lambda m: iso(now - timedelta(days=int(m.group(1)))), out)
    return out.replace("{loc}", loc or "")


class Site:
    def __init__(self, out: Path, base: str):
        self.out, self.base = out, base
        self.index: dict[str, dict] = {}
        self.summaries: dict[str, dict] = {}
        self.alerts: list[dict] = []

    def save(self, url: str, status: int, content_type: str, body: bytes) -> None:
        key = canonical(url)
        ext = ".json" if "json" in content_type else ".bin"
        name = hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:16] + ext
        (self.out / "v1data" / name).write_bytes(body)
        self.index[key] = {"f": name, "s": status, "t": content_type}

    def write_index(self, generated_at: str) -> None:
        doc = {"generated_at": generated_at, "entries": dict(sorted(self.index.items()))}
        (self.out / "v1data" / "_index.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                                                         encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- web
HTML_MODULE = re.compile(r'<script\s+type="module"')
ABS_NAV = re.compile(r'(href|src)="/(v2|clasica)/')


def _rewrite_html(text: str, base: str, *, relative_prefix: str = "") -> str:
    """Boot de Pages primero; módulos en espera hasta que el service worker controle la página; enlaces
    absolutos de la web (/v2/…) bajo la base; y, en clasica/, las rutas relativas a la raíz del sitio."""
    if relative_prefix:
        text = re.sub(r'(href|src)="(?![#/]|[a-z]+:)([^"]+)"', lambda m: f'{m.group(1)}="{relative_prefix}{m.group(2)}"',
                      text)
    text = ABS_NAV.sub(lambda m: f'{m.group(1)}="{base}{m.group(2)}/', text)
    text = HTML_MODULE.sub('<script type="text/x-otea-module"', text)
    boot = (f'<script src="{base}pages/boot.js" data-base="{base}"></script>\n'
            f'  <script src="{base}pages/edition.js" defer></script>')
    return re.sub(r"<head([^>]*)>", lambda m: f"<head{m.group(1)}>\n  {boot}", text, count=1)


def build_web(out: Path, base: str, registry) -> None:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(WEB, out, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # Portada de Pages y V1 en clasica/ (con sus páginas: los enlaces relativos de la V1 siguen dentro)
    (out / "clasica").mkdir()
    for name in ("index.html", "mapa.html", "emergencia.html", "login.html"):
        src = WEB / name
        if src.exists():
            (out / "clasica" / name).write_text(_rewrite_html(src.read_text(encoding="utf-8"), base,
                                                              relative_prefix="../"), encoding="utf-8", newline="\n")
    shutil.copyfile(WEB / "pages" / "index.html", out / "index.html")
    for html in out.rglob("*.html"):
        if html.parent.name == "clasica":
            continue
        html.write_text(_rewrite_html(html.read_text(encoding="utf-8"), base), encoding="utf-8", newline="\n")
    # Un solo service worker: los sw.js de la V1 y la V2 cargan el de Pages
    stub = f'self.OTEA_BASE = "{base}";\nimportScripts("{base}pages/sw-core.js");\n'
    for sw in (out / "sw.js", out / "v2" / "sw.js"):
        sw.write_text(stub, encoding="utf-8", newline="\n")
    for p in registry.active():
        if p.web_dir and p.web_dir.is_dir():
            shutil.copytree(p.web_dir, out / "v1" / "plugins" / p.id / "web",
                            ignore=shutil.ignore_patterns("__pycache__"))
    (out / ".nojekyll").write_text("", encoding="utf-8")
    (out / "v1data").mkdir()


# ---------------------------------------------------------------- respuestas
def _get(client, site: Site, url: str) -> dict | None:
    resp = client.get("/v1" + url)
    ctype = resp.headers.get("content-type", "application/json").split(";")[0]
    site.save(url, resp.status_code, ctype, resp.content)
    if resp.status_code == 200 and "json" in ctype:
        return resp.json()
    return None


def export_responses(client, site: Site, cities: dict, now: datetime) -> dict:
    stats = {"global": 0, "cities": 0, "extra": 0, "errors": 0}
    for t in GLOBAL:
        _get(client, site, fill(t, now))
        stats["global"] += 1
    layers = _get(client, site, "/layers") or {}
    for layer in layers.get("data", []):
        if layer.get("frames_url"):
            _get(client, site, f"/layers/{layer['id']}/frames")
            stats["extra"] += 1
    # Segundo nivel: la serie de España y de cada ámbito de embalses, y la de cada estación SAIH
    emb = (_get(client, site, "/x/embalses/resumen") or {}).get("data") or {}
    for block in [emb.get("national") or {}, *(emb.get("ambitos") or [])]:
        if block.get("slug"):
            _get(client, site, f"/x/embalses/serie/{block['slug']}?years=6")
            stats["extra"] += 1
    saih = (_get(client, site, "/x/saih/estaciones") or {}).get("data") or {}
    for g in [*saih.get("gauges", []), *saih.get("reservoirs", []), *saih.get("rain", [])]:
        if g.get("id"):
            _get(client, site, f"/x/saih/serie/{g['id']}?hours=48")
            stats["extra"] += 1
    locations = (_get(client, site, "/locations") or {}).get("data", [])
    site.summaries = {}
    for loc in locations:
        for t in PER_CITY:
            body = _get(client, site, fill(t, now, loc["id"]))
            if t.startswith("/weather/summary") and body:
                site.summaries[loc["id"]] = body["data"]
            stats["cities"] += 1
    site.alerts = ((_get(client, site, "/alerts") or {}).get("data") or {}).get("alerts", [])
    stats["errors"] = sum(1 for e in site.index.values() if e["s"] >= 400)
    return stats


LEVEL_RANK = {"yellow": 1, "orange": 2, "red": 3}


def resumen_json(site: Site, cities: dict, locations: list[dict]) -> None:
    """Lo que pinta la portada de cada ciudad, en un fichero: temperatura, cielo, máx./mín. y peor aviso de su zona."""
    from pages_cities import point_in_geometry  # el mismo punto en polígono que el generador

    from dash_core.store.models import cell_key
    zones = json.loads((ROOT / "plugins" / "meteoalarm" / "web" / "zonas_emma_es.json").read_text(encoding="utf-8"))
    by_site = {loc["site_key"]: loc["id"] for loc in locations}
    level_by_zone: dict[str, str] = {}
    for a in site.alerts:
        for area in a.get("areas") or []:
            code = (area.get("geocodes") or {}).get("EMMA_ID")
            lv = a.get("level")
            if code and lv in LEVEL_RANK and LEVEL_RANK[lv] > LEVEL_RANK.get(level_by_zone.get(code, ""), 0):
                level_by_zone[code] = lv
    out = {}
    for c in cities["cities"]:
        zone = next((z["properties"]["code"] for z in zones["features"]
                     if point_in_geometry(c["lon"], c["lat"], z["geometry"])), None)
        s = site.summaries.get(by_site.get(cell_key(c["lat"], c["lon"]), ""), {})
        cur = s.get("current") or {}
        daily = next(iter((s.get("daily") or {}).values()), {}).get("series", {})

        def first(var, daily=daily):
            pts = daily.get(var) or []
            return pts[0][1] if pts else None
        out[c["slug"]] = {"temperature": (cur.get("temperature_2m") or {}).get("value"),
                          "weather_code": (cur.get("weather_code") or {}).get("value"),
                          "max": first("temperature_2m_max"), "min": first("temperature_2m_min"),
                          "emma": zone, "alert_level": level_by_zone.get(zone)}
    (site.out / "pages" / "resumen.json").write_text(json.dumps({"cities": out}, ensure_ascii=False),
                                                     encoding="utf-8", newline="\n")


def city_pages(site: Site, cities: dict, locations: list[dict]) -> None:
    """URLs para compartir: c/<comunidad>/ abre la portada en esa comunidad y c/<comunidad>/<ciudad>/ la V2 en la ciudad."""
    from dash_core.store.models import cell_key
    by_site = {loc["site_key"]: loc["id"] for loc in locations}
    names = {c["slug"]: c["name"] for c in cities["communities"]}

    def page(title: str, script: str) -> str:
        return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><title>{title} · Otea</title>'
                f'<meta name="viewport" content="width=device-width, initial-scale=1"><script>{script}</script>'
                f'</head><body><p>Abriendo {title}…</p></body></html>\n')
    for slug, name in names.items():
        d = site.out / "c" / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(page(name, f'location.replace("../../#{slug}")'), encoding="utf-8", newline="\n")
    for c in cities["cities"]:
        loc_id = by_site.get(cell_key(c["lat"], c["lon"]))
        if not loc_id:
            continue
        d = site.out / "c" / c["community"] / c["slug"]
        d.mkdir(parents=True, exist_ok=True)
        js = (f'try{{localStorage.setItem("otea.v2.location",JSON.stringify("{loc_id}"));'
              f'localStorage.setItem("dt.location",JSON.stringify("{loc_id}"))}}catch(e){{}}'
              f'location.replace("../../../v2/"+location.hash)')
        (d / "index.html").write_text(page(c["name"], js), encoding="utf-8", newline="\n")


async def tiles_json(app, out: Path) -> dict:
    """Plantilla original de cada capa (sin proxy): xyz, wms o la URL de cada fotograma (la resuelve su plugin)."""
    import time

    from dash_core.layers import FrameIndex, default_time
    index, now, layers = FrameIndex(), time.time(), {}
    for layer_id, (layer, ctx) in sorted(app.state.registry.layers().items()):
        d = {"kind": layer.kind, "time": layer.time, "default_time": default_time(layer, now)}
        if layer.time == "frames":
            try:
                frames = await index.frames(layer, ctx.frame_resolvers.get(layer.id), now)
            except Exception:  # noqa: BLE001 - sin fotogramas, la capa queda fuera del sitio
                continue
            if not frames:
                continue
            d["frames"] = {f.id: f.url for f in frames if f.url}
            d["last_frame"] = frames[-1].id
        elif layer.kind == "wms":
            d.update(url=layer.url, layers=layer.wms_layers, version=layer.wms_version, format=layer.wms_format,
                     tile_size=layer.tile_size)
        else:
            d["url"] = layer.url
        layers[layer_id] = d
    doc = {"layers": layers}
    (out / "pages" / "tiles.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8",
                                              newline="\n")
    return doc


def static_json(site: Site, cities: dict, locations: list[dict], cfg: dict, generated_at: str) -> None:
    from dash_core.store.models import cell_key
    by_site = {loc["site_key"]: loc["id"] for loc in locations}
    import os
    repo = os.environ.get("GITHUB_REPOSITORY")          # en Actions: <usuario>/<repo>
    doc = {"mode": "static", "generated_at": generated_at, "base": site.base, "title": cfg["site"]["title"],
           "tagline": cfg["site"]["tagline"],
           "data_repo": cfg["site"].get("data_repo") or (f"https://github.com/{repo}/tree/data" if repo else None),
           "edition": cfg.get("edition"),            # tema de esta edición y enlaces a la familia (pages/edition.js)
           "communities": cities["communities"],
           "cities": [{**{k: c[k] for k in ("slug", "name", "province", "community", "lat", "lon", "timezone")},
                       "location_id": by_site.get(cell_key(c["lat"], c["lon"]))} for c in cities["cities"]]}
    (site.out / "static.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8",
                                          newline="\n")
    shutil.copyfile(PAGES_DIR / "provincias.geojson", site.out / "pages" / "provincias.geojson")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # consola de Windows (cp1252)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--base", help="ruta del sitio (por defecto la de pages.yaml)")
    args = ap.parse_args(argv)
    from fastapi.testclient import TestClient
    from pages_run import _app

    cfg = load_config()
    base = args.base or cfg["site"]["base"]
    app = _app()
    now = datetime.now(UTC)
    generated_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    with TestClient(app) as client:
        build_web(args.out, base, app.state.registry)
        site = Site(args.out, base)
        stats = export_responses(client, site, load_cities(), now)
        stats["layers"] = len(client.portal.call(tiles_json, app, args.out)["layers"])
        site.write_index(generated_at)
        locations = client.get("/v1/locations").json()["data"]
        static_json(site, load_cities(), locations, cfg, generated_at)
        resumen_json(site, load_cities(), locations)
        city_pages(site, load_cities(), locations)
    print(json.dumps({"base": base, "entries": len(site.index), **stats}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

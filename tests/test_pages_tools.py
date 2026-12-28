"""Herramientas de la edición Pages: ciudades, privacidad, datos abiertos e ingesta suelta (tools/pages_*)."""

import gzip
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import open_data  # noqa: E402
import pages_cities  # noqa: E402
import privacy_check  # noqa: E402
from pages_common import load_cities, load_config  # noqa: E402
from pages_run import due  # noqa: E402

CONFIG = {
    "privacy": {"exclude_sites": ["c:10.00,20.00"], "exclude_location_ids": ["privado123"],
                "exclude_location_names": ["Mi Pueblo"], "exclude_points": [[10.0, 20.0]]},
    "open_data": {"git_tables": ["locations", "observations"], "release_tables": ["forecasts", "forecast_issues"],
                  "kv_prefixes": ["open-meteo:backfill:"], "max_file_mb": 20, "daily_files_from": "2026-10-01"},
}
CITIES = {"communities": [{"slug": "madrid", "name": "Comunidad de Madrid", "capital": "madrid", "provinces": []}],
          "cities": [{"slug": "madrid", "name": "Madrid", "community": "madrid", "lat": 40.41694, "lon": -3.70333}]}


# ---------------------------------------------------------------- ciudades
def test_generated_cities_cover_spain():
    doc = load_cities()
    cities, communities = doc["cities"], doc["communities"]
    assert len(communities) == 19 and len(cities) == 54          # 52 capitales + Mérida y Santiago
    slugs = [c["slug"] for c in cities]
    assert len(set(slugs)) == len(slugs)
    assert {c["capital"] for c in communities} <= set(slugs)
    assert {c["community"] for c in cities} == {c["slug"] for c in communities}
    canarias = {c["timezone"] for c in cities if c["community"] == "canarias"}
    assert canarias == {"Atlantic/Canary"}
    zones = [z for c in cities if c["slug"] not in ("merida", "santiago-de-compostela") for z in c["emma"]]
    assert len(zones) == len(set(zones)) == 233                  # cada zona EMMA en una sola provincia
    assert all(35 < c["lat"] < 44 and -4 < c["lon"] < 5 or c["community"] == "canarias" or c["lon"] < -4
               for c in cities)


def test_geometry_helpers():
    square = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]],
                                                 [[0.5, 0.5], [1, 0.5], [1, 1], [0.5, 1], [0.5, 0.5]]]}
    assert pages_cities.point_in_geometry(1.5, 1.5, square)
    assert not pages_cities.point_in_geometry(0.75, 0.75, square)   # dentro del agujero
    assert not pages_cities.point_in_geometry(3, 1, square)
    line = [[0, 0], [1, 0.001], [2, 0], [3, 0]]
    assert pages_cities._rdp(line, 0.01) == [[0, 0], [3, 0]]
    ring = [[0, 0], [1, 0], [1, 1], [0.5, 1.001], [0, 1], [0, 0]]               # cerrado: no desaparece
    simplified = pages_cities.simplify({"type": "Polygon", "coordinates": [ring]}, eps=0.01)
    assert simplified["coordinates"][0][0] == [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]
    assert pages_cities.slugify("Donostia / San Sebastián") == "donostia-san-sebastian"


def test_provinces_geojson_has_shapes():
    import json
    geo = json.loads((ROOT / "infrastructure" / "pages" / "provincias.geojson").read_text(encoding="utf-8"))
    assert len(geo["features"]) == 52
    assert all(f["geometry"]["coordinates"] and len(f["geometry"]["coordinates"][0][0]) >= 4 for f in geo["features"])


def test_pages_config_is_consistent():
    cfg = load_config()
    assert cfg["site"]["base"].startswith("/") and cfg["site"]["base"].endswith("/")
    assert set(cfg["open_data"]["git_tables"]).isdisjoint(cfg["open_data"]["release_tables"])
    assert not any(p.startswith(("keys:", "prefs", "plugin-settings")) for p in cfg["open_data"]["kv_prefixes"])
    assert isinstance(cfg["privacy"], dict)


def test_edition_block_links_the_family():
    import yaml
    cfg = load_config()
    if "edition" not in cfg:
        pytest.skip("la carpeta de desarrollo no es una edición temática")
    ed = cfg["edition"]
    ids = {yaml.safe_load(f.read_text(encoding="utf-8"))["id"] for f in (ROOT / "plugins").glob("*/plugin.yaml")}
    assert set(cfg["disabled_plugins"]) <= ids                       # ningún plugin desactivado que no exista
    assert set(cfg.get("plugin_settings") or {}) <= ids - set(cfg["disabled_plugins"])   # ajustes solo de los activos
    assert ed["id"] in {"global", "tiempo", "transporte", "alertas"} and ed["self"]["id"] == ed["id"]
    repo = ed["self"]["url"].split("/")[3]
    assert ed["self"]["url"].startswith("https://") and cfg["site"]["base"] == f"/{repo}/"
    links = [ed["self"], *ed["siblings"], *([ed["parent"]] if "parent" in ed else [])]
    assert len({s["id"] for s in links}) == len(links) >= 3         # las ediciones publicadas, una vez cada una
    assert all(s["name"] and s["summary"] and s["url"].endswith("/") for s in links)
    assert ("parent" in ed) == (ed["id"] != "global")               # solo el Global es el proyecto completo
    assert ed["landing"].startswith("v2/") and ed["headline"] and ed["lead"] and ed["covers"]


# ---------------------------------------------------------------- privacidad
def _write(path: Path, text: str, gz: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(text.encode()) if gz else text.encode())


def test_privacy_check_finds_places_secrets_and_paths(tmp_path):
    _write(tmp_path / "a.json", '{"location_id": "privado123"}')
    _write(tmp_path / "b.json.gz", '{"lat": 10.0, "lon": 20.0}', gz=True)
    _write(tmp_path / "v1" / "locations" / "index.json", '[{"name": "Mi Pueblo"}]')
    _write(tmp_path / "c.json", '{"u": "https://x.org/?api_key=ABCDEFGHIJKLMNOPQRSTUV"}')
    _write(tmp_path / "d.json", '{"u": "dGhlLXNlY3JldC12YWx1ZQ"}')                 # base64 del secreto
    _write(tmp_path / "otros" / "c_10_00_20_00" / "1940.csv", "x")
    problems = privacy_check.scan([tmp_path], CONFIG, secrets={"secreto prueba": "the-secret-value"})
    joined = "\n".join(problems)
    for needle in ("a.json: lugar excluido", "b.json.gz: coordenadas", "index.json: nombre", "c.json: parámetro",
                   "d.json: aparece el valor de secreto prueba", "c_10_00_20_00: el nombre"):
        assert needle in joined, needle


def test_privacy_check_ignores_public_mentions(tmp_path):
    # El municipio en datos públicos ajenos (una calle, una estación) no delata nada; 10.05 no es 10.0
    _write(tmp_path / "osm.json", '{"street": "Calle de Mi Pueblo", "lat": 10.05, "lon": 20.0}')
    _write(tmp_path / "app.js", 'fetch(`/v1/x?key=${k}`)')
    assert privacy_check.scan([tmp_path], CONFIG, secrets={}) == []


# ---------------------------------------------------------------- datos abiertos
async def _db(tmp_path) -> Path:
    from dash_core.store.models import Observation
    from dash_core.store.sqlite import SQLiteStore
    path = tmp_path / "src.sqlite3"
    store = SQLiteStore(path)
    await store.add_location(name="Madrid", lat=40.41694, lon=-3.70333, timezone="Europe/Madrid")
    await store.add_location(name="Mi Pueblo", lat=10.0, lon=20.0)
    rows = [Observation("open-meteo", "reanalysis", "c:40.42,-3.70", "temperature_2m_max", f"19{y}-06-01T00:00:00Z",
                        30.0 + y / 10) for y in range(40, 45)]
    now = "2026-10-21T10:00:00Z"
    rows += [Observation("open-meteo", "model_current", "c:40.42,-3.70", "temperature_2m", now, 18.5),
             Observation("open-meteo", "model_current", "c:10.00,20.00", "temperature_2m", now, 25.0)]
    await store.upsert_observations(rows)
    await store.kv_set("open-meteo:backfill:c:40.42,-3.70", {"daily_until": "1944-12-31"})
    await store.kv_set("open-meteo:backfill:c:10.00,20.00", {"daily_until": "1944-12-31"})
    await store.kv_set("keys:aemet_api_key", {"fingerprint": "abc"})
    store.close()
    return path


async def test_open_data_export_is_partitioned_private_and_deterministic(tmp_path):
    db = await _db(tmp_path)
    out = tmp_path / "out"
    written = open_data.Exporter(db, out, CONFIG, CITIES).run(full=True)
    assert "datos/observations/historico/madrid/madrid/1940.csv.gz" in written
    assert "datos/observations/diario/2026/10/2026-10-21.csv.gz" in written
    assert privacy_check.scan([out], CONFIG, secrets={}) == []
    kv = gzip.decompress((out / "datos/_estado/kv.csv.gz").read_bytes()).decode()
    assert "c:40.42,-3.70" in kv and "keys:" not in kv
    day = gzip.decompress((out / "datos/observations/diario/2026/10/2026-10-21.csv.gz").read_bytes()).decode()
    assert day.count("\n") == 2                                    # cabecera + Madrid (sin Mi Pueblo)
    before = {p: p.read_bytes() for p in out.rglob("*.csv.gz")}
    assert open_data.Exporter(db, out, CONFIG, CITIES).run(full=True) == []   # mismos bytes: nada nuevo
    assert before == {p: p.read_bytes() for p in out.rglob("*.csv.gz")}


async def test_open_data_round_trip(tmp_path):
    from dash_core.store.sqlite import SQLiteStore
    db = await _db(tmp_path)
    out = tmp_path / "out"
    open_data.Exporter(db, out, CONFIG, CITIES).run(full=True)
    store = SQLiteStore(tmp_path / "rebuilt.sqlite3")
    try:
        counts = await open_data.import_dir(out, store)
        assert counts == {"locations": 1, "observations": 6}
        series = await store.series("c:40.42,-3.70", "temperature_2m_max")
        assert [round(p["v"], 1) for p in series] == [34.0, 34.1, 34.2, 34.3, 34.4]
        assert await store.kv_get("open-meteo:backfill:c:40.42,-3.70") == {"daily_until": "1944-12-31"}
    finally:
        store.close()


async def test_open_data_splits_big_files(tmp_path):
    from dash_core.store.models import Observation
    from dash_core.store.sqlite import SQLiteStore
    db = await _db(tmp_path)
    store = SQLiteStore(db)
    await store.upsert_observations([Observation("open-meteo", "reanalysis", "c:40.42,-3.70", f"v{i}",
                                                 "1940-01-01T00:00:00Z", float(i)) for i in range(400)])
    store.close()
    cfg = {**CONFIG, "open_data": {**CONFIG["open_data"], "max_file_mb": 0.002}}      # unos 2 KB por fichero
    out = tmp_path / "out"
    written = open_data.Exporter(db, out, cfg, CITIES).run(full=True)
    parts = sorted(w for w in written if "historico/madrid/madrid/1940-parte-" in w)
    assert len(parts) >= 2
    assert all((out / w).stat().st_size <= 0.002 * 1024 * 1024 for w in parts)
    lines = sum(len(gzip.decompress((out / w).read_bytes()).decode().splitlines()) - 1 for w in parts)
    assert lines == 401                                                # las 400 nuevas y la de 1940


# ---------------------------------------------------------------- ingesta suelta
@pytest.mark.parametrize(("schedule", "last", "now", "expected"), [
    ("*/15 * * * *", None, "2026-10-22T10:00", True),                  # nunca ha corrido
    ("7 * * * *", "2026-10-22T09:30", "2026-10-22T10:00", False),     # entre 09:30 y 10:00 no hay ningún :07
    ("7 * * * *", "2026-10-22T09:30", "2026-10-22T10:30", True),      # las 10:07
    ("20 7 * * 3", "2026-10-20T00:00", "2026-10-22T10:00", True),     # miércoles 07:20
    ("20 7 * * 3", "2026-10-22T08:00", "2026-10-22T10:00", False),
])
def test_due(schedule, last, now, expected):
    def t(s):
        return datetime.fromisoformat(s).replace(tzinfo=UTC) if s else None
    assert due(schedule, t(last), t(now)) is expected


# ---------------------------------------------------------------- sitio estático
def test_canonical_request_matches_service_worker():
    """La petición canónica del exportador (Python) y la del service worker (JS) tienen que coincidir."""
    import json
    import shutil
    import subprocess

    import export_static
    samples = ["/v1/events?types=earthquake&from=2026-01-01T00:00:00Z&limit=3000",
               "/v1/history/series?variable=t&location_id=abc&agg=month&from=1936-01-01T00:00:00Z&stat=avg",
               "/v1/nearby?location_id=abc&min_level=yellow&limit=6", "/v1/plugins",
               "/v1/alerts?geocode=ES072&min_severity=minor&sources=meteoalarm"]
    py = [export_static.canonical(s) for s in samples]
    assert py[0] == "/events?types=earthquake" and py[2] == "/nearby?location_id=abc&min_level=yellow"
    node = shutil.which("node")
    if not node:
        pytest.skip("sin node")
    pages = ROOT / "apps" / "web" / "static" / "pages"
    sw = (pages / "sw-core.js").read_text(encoding="utf-8")
    fn = sw[sw.index("function canonical("):sw.index("async function exported(")]
    drop = json.loads((pages / "static-keys.json").read_text(encoding="utf-8"))["drop"]
    script = (fn + f"const drop = new Set({json.dumps(drop)}); const samples = {json.dumps(samples)};"
              "console.log(JSON.stringify(samples.map((s) => { const u = new URL(s, 'http://x');"
              " return canonical(u.pathname.slice(3) || '/', u.searchParams, drop); })));")
    js = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert js == py


def test_html_rewrite_defers_modules_and_rebases_links():
    import export_static
    html = ('<html><head><meta charset="utf-8"><script type="module" src="panel.js"></script></head>'
            '<body><a href="/v2/#panel">x</a><a href="#lugar">y</a><img src="icons/a.svg"></body></html>')
    out = export_static._rewrite_html(html, "/otea/")
    assert '<script src="/otea/pages/boot.js" data-base="/otea/"></script>' in out
    assert 'type="text/x-otea-module" src="panel.js"' in out and 'type="module"' not in out
    assert 'href="/otea/v2/#panel"' in out and 'href="#lugar"' in out and 'src="icons/a.svg"' in out
    clasica = export_static._rewrite_html(html, "/otea/", relative_prefix="../")
    assert 'src="../icons/a.svg"' in clasica and 'src="../panel.js"' in clasica and 'href="#lugar"' in clasica


def test_pages_retention_file_is_valid(make_settings):
    import yaml

    from dash_core import retention
    path = ROOT / "infrastructure" / "pages" / "retention.yaml"
    settings = make_settings()
    cfg = retention.parse(yaml.safe_load(path.read_text(encoding="utf-8")), retention.defaults(settings), str(path))
    assert 1 <= cfg.as_dict()["tables"]["forecasts"]["keep_days"] <= 3      # cada edición fija el suyo


def test_workflows_publish_only_after_privacy_check():
    import yaml
    for name in ("pages.yml", "open-data.yml"):
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
        assert "pull_request_target" not in (wf.get(True) or wf.get("on"))          # PyYAML lee «on» como True
        steps = [s.get("run") or s.get("uses") or "" for job in wf["jobs"].values() for s in job["steps"]]
        assert all(isinstance(s, str) for s in steps)
        text = "\n".join(steps)
        assert "privacy_check.py" in text
        for publish in ("upload-pages-artifact", "git push", "gh release upload"):
            if publish in text:
                assert text.index("privacy_check.py") < text.index(publish), (name, publish)


def test_changelog_has_notes_for_the_current_version():
    """release.yml saca las notas de la versión de CHANGELOG.md: sin su sección, la release no sale."""
    import re
    version = re.search(r'(?m)^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8")).group(1)
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = re.search(rf"(?ms)^## {re.escape(version)}$(.*?)(?=^## |\Z)", changelog)
    assert section and section.group(1).strip()

"""Genera el esqueleto de un plugin nuevo que ya cumple la conformidad.

Uso: python tasks.py new-plugin <id> [--declarative] [--host api.ejemplo.org] [--category hazards]

Crea plugins/<id_con_guiones_bajos>/ con plugin.yaml, __init__.py (si no es declarativo), una fixture
SINTETICA_ejemplo.json, fixtures/replay.yaml y tests/, y añade la fuente al catálogo
(docs/catalogo/scripts/clasificar_kit185.py → fuentes_dash.json). Después:
  1. Verifica el endpoint y el formato reales y sustituye la fixture sintética por una captura real.
  2. Ajusta allowed_hosts, el mapeo y los tests.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG_SCRIPT = ROOT / "docs" / "catalogo" / "scripts" / "clasificar_kit185.py"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")

FIXTURE = """{
  "items": [
    {"id": "ej-1", "title": "Evento de ejemplo", "time": "2026-10-20T10:00:00Z", "lat": 40.4168, "lon": -3.7038}
  ]
}
"""

REPLAY = """# Respuestas que sustituyen a la red en los tests y en el modo replay (DT_HTTP_REPLAY=fixtures).
# Formato: docstring de dash_core/testing.py. Gana la primera regla que coincide.
# TODO: sustituye la fixture SINTETICA_* por una respuesta real capturada del endpoint.
routes:
  - {{ host: {host}, path: /eventos, fixture: SINTETICA_ejemplo.json }}
"""

MANIFEST_HEAD = """id: {id}
name: {name}
version: 0.1.0
category: {category}
description: TODO describe qué datos trae y con qué frecuencia.
requires: {{ network: internet }}
permissions: {{ allowed_hosts: [{host}] }}
offline: cached
attribution: "TODO atribución exigida por la fuente"
"""

MANIFEST_DECLARATIVE = """
components:
  - id: ultimos
    kind: events
    schedule: "*/30 * * * *"
    run_on_start: true
    request: {{ url: "https://{host}/eventos" }}
    items: items
    map:
      external_id: id
      type: {{ value: other }}
      title: title
      started_at: {{ path: time, format: iso }}
      lat: lat
      lon: lon
"""

INIT = '''"""{name}: TODO describe la fuente, su cuota y sus términos."""

from fastapi import APIRouter

from dash_core.sdk import CoreContext, Event, LicenseNotice, Plugin, envelope, norm_iso

SOURCE = "{id}"
URL = "https://{host}/eventos"
NOTICE = LicenseNotice(source=SOURCE, license="TODO", text="TODO atribución", url="https://{host}/")


def normalize(payload: dict) -> list[Event]:
    """Normalización pura (sin E/S): respuesta de la fuente -> eventos canónicos."""
    return [Event(SOURCE, str(item["id"]), "other", norm_iso(item["time"]), lat=item.get("lat"),
                  lon=item.get("lon"), title=item.get("title"))
            for item in payload.get("items", [])]


class {cls}(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("poll", self.poll, "*/30 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/latest", summary="Últimos eventos de la fuente")
        async def latest():
            rows = await ctx.store.query_events(sources=[SOURCE], limit=100)
            return envelope(rows, sources=[SOURCE], license_notices=[NOTICE], total_count=len(rows))

        ctx.add_router(router)

    async def poll(self) -> None:
        async with self.ctx.ingest(SOURCE, "eventos") as run:
            resp = await self.ctx.http.get(URL)
            run.calls += 1
            resp.raise_for_status()
            run.add(await self.ctx.store.upsert_events(normalize(resp.json())))


def create_plugin() -> Plugin:
    return {cls}()
'''

TEST_PYTHON = '''from pathlib import Path

from dash_core.testing import load_fixture, make_ctx
from dt_plugins.{pkg} import create_plugin, normalize

PLUGIN_DIR = Path(__file__).parents[1]


def test_normalize_fixture():
    events = normalize(load_fixture(PLUGIN_DIR, "SINTETICA_ejemplo.json"))
    assert events and events[0].started_at.endswith("Z")


async def test_poll_ingests_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    rows = await ctx.store.query_events(sources=["{id}"])
    assert len(rows) == 1
    await ctx.http.aclose()
    ctx.store.close()
'''

TEST_DECLARATIVE = '''from pathlib import Path

from fastapi.testclient import TestClient

from dash_core.testing import make_app, make_registry, make_settings

PLUGIN_DIR = Path(__file__).parents[1]


def test_component_ingests_from_replay(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGIN_DIR.parent, disabled_plugins=[])
    registry = make_registry(settings)
    assert registry.plugins["{id}"].status == "loaded"
    tasks = {{t.name: t for t in registry.tasks()}}
    with TestClient(make_app(settings, registry)) as client:
        client.portal.call(tasks["{id}.ultimos"].fn)
        events = client.get("/v1/events", params={{"sources": "{id}"}}).json()
    assert events["features"]
'''


def class_name(plugin_id: str) -> str:
    return "".join(part.capitalize() for part in re.split(r"[-_]", plugin_id)) + "Plugin"


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")  # LF también en Windows, como el resto del repo


def add_to_catalog(plugin_id: str, name: str, script: Path = CATALOG_SCRIPT) -> bool:
    """Añade la fuente a FALTAN en el script del catálogo y lo regenera. False si ya estaba."""
    text = script.read_text(encoding="utf-8")
    if f'"{plugin_id}"' in text:
        return False
    marker = "FALTAN = [\n"
    if marker not in text:
        raise RuntimeError(f"no encuentro la lista FALTAN en {script}")
    entry = f'    ("{name}", "C-REST", "{plugin_id}", "Global", "P3", "-"),\n'
    start = text.index(marker) + len(marker)
    end = text.index("\n]\n", start) + 1
    _write(script, text[:end] + entry + text[end:])
    subprocess.run([sys.executable, str(script)], check=True, stdout=subprocess.DEVNULL)
    return True


def create(plugin_id: str, *, declarative: bool, host: str, category: str, plugins_dir: Path,
           catalog: bool = True) -> Path:
    if not ID_RE.match(plugin_id):
        raise ValueError(f"id inválido {plugin_id!r}: minúsculas, dígitos y guiones (2–49 caracteres)")
    pkg = plugin_id.replace("-", "_")
    target = plugins_dir / pkg
    if target.exists():
        raise FileExistsError(f"ya existe {target}")
    name = plugin_id.replace("-", " ").title()
    fmt = dict(id=plugin_id, pkg=pkg, name=name, host=host, category=category, cls=class_name(plugin_id))
    (target / "fixtures").mkdir(parents=True)
    (target / "tests").mkdir()
    manifest = MANIFEST_HEAD.format(**fmt) + (MANIFEST_DECLARATIVE.format(**fmt) if declarative else "")
    _write(target / "plugin.yaml", manifest)
    _write(target / "fixtures" / "SINTETICA_ejemplo.json", FIXTURE)
    _write(target / "fixtures" / "replay.yaml", REPLAY.format(**fmt))
    if declarative:
        _write(target / "tests" / f"test_{pkg}.py", TEST_DECLARATIVE.format(**fmt))
    else:
        _write(target / "__init__.py", INIT.format(**fmt))
        _write(target / "tests" / f"test_{pkg}.py", TEST_PYTHON.format(**fmt))
    if catalog:
        add_to_catalog(plugin_id, name)
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python tasks.py new-plugin", description=__doc__.splitlines()[0])
    ap.add_argument("id", help="id del plugin, p. ej. ign-sismos")
    ap.add_argument("--declarative", action="store_true", help="plugin sin código (components en plugin.yaml)")
    ap.add_argument("--host", default="api.ejemplo.org", help="host de la API (allowed_hosts)")
    ap.add_argument("--category", default="hazards")
    ap.add_argument("--plugins-dir", type=Path, default=ROOT / "plugins")
    ap.add_argument("--no-catalog", action="store_true", help="no tocar docs/catalogo")
    args = ap.parse_args(argv)
    target = create(args.id, declarative=args.declarative, host=args.host, category=args.category,
                    plugins_dir=args.plugins_dir, catalog=not args.no_catalog)
    print(f"creado {target}")
    print("Siguiente: verifica el endpoint real, captura una fixture real y ajusta plugin.yaml, replay.yaml y tests.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

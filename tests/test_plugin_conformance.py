"""Conformidad de plugins: las reglas del proyecto comprobadas para cada plugin."""

import ast
import json
import re
from pathlib import Path

import pytest

from conftest import PLUGINS, ROOT
from dash_core.plugins.manifest import PluginManifest
from dash_core.testing import REPLAY_FILE, load_replay_routes

PLUGIN_DIRS = sorted(p.parent for p in PLUGINS.glob("*/plugin.yaml"))
CATALOG = ROOT / "docs" / "catalogo" / "fuentes_dash.json"
SDK_ONLY = {"dash_core.sdk"}
SDK_AND_TESTING = {"dash_core.sdk", "dash_core.testing"}


def _catalog_ids() -> set[str]:
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    return {f["plugin"] for f in [*data["fuentes"], *data["faltan_en_kit"]]}


def _core_imports(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module]
        elif isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        else:
            continue
        found += [(node.lineno, n) for n in names if n == "dash_core" or n.startswith("dash_core.")]
    return found


@pytest.fixture(params=PLUGIN_DIRS, ids=lambda d: d.name)
def plugin(request) -> tuple[Path, PluginManifest]:
    return request.param, PluginManifest.from_file(request.param / "plugin.yaml")


def test_plugins_found():
    assert len(PLUGIN_DIRS) >= 12


def test_imports_only_public_sdk(plugin):
    directory, _ = plugin
    bad = []
    for py in directory.rglob("*.py"):
        allowed = SDK_AND_TESTING if "tests" in py.relative_to(directory).parts else SDK_ONLY
        bad += [f"{py.relative_to(PLUGINS)}:{line} importa {mod}" for line, mod in _core_imports(py)
                if mod not in allowed]
    assert not bad, "Los plugins solo pueden importar dash_core.sdk (y dash_core.testing en tests):\n" + "\n".join(bad)


def test_directory_matches_id(plugin):
    directory, manifest = plugin
    assert directory.name.isidentifier()
    assert directory.name == manifest.id.replace("-", "_"), f"{directory.name} != id {manifest.id}"


def test_network_plugins_declare_minimal_hosts(plugin):
    _, manifest = plugin
    hosts = manifest.permissions.allowed_hosts
    if manifest.requires.network == "internet":
        assert hosts, "network: internet sin allowed_hosts"
    assert all(h == h.lower() and "/" not in h and "*" not in h for h in hosts), hosts


def test_fixtures_and_replay(plugin):
    directory, manifest = plugin
    fixtures = directory / "fixtures"
    data_files = [f for f in fixtures.glob("*") if f.is_file() and f.name != REPLAY_FILE] if fixtures.is_dir() else []
    talks_to_sources = manifest.requires.network != "none"   # los addons de servicio no tienen fuente externa
    if talks_to_sources and (manifest.components or (directory / "__init__.py").exists()):
        assert data_files, "falta una fixture real en fixtures/ (si es sintética: SINTETICA_*)"
    for f in data_files:
        if re.search(r"sint[eé]tic|synthetic|fake", f.name, re.IGNORECASE):
            assert f.name.startswith("SINTETICA_"), f"fixture sintética mal nombrada: {f.name}"
    if manifest.requires.network == "internet":
        routes = load_replay_routes(directory)
        assert routes, f"falta fixtures/{REPLAY_FILE}: el modo replay no podría servir {manifest.id}"
        hosts = set(manifest.permissions.allowed_hosts)
        assert {r.host for r in routes} <= hosts, "replay.yaml con hosts fuera de allowed_hosts"
        for r in routes:
            assert r.fixture_path is None or r.fixture_path.exists(), f"no existe {r.fixture_path}"


def test_listed_in_catalog(plugin):
    _, manifest = plugin
    assert manifest.id in _catalog_ids(), (
        f"{manifest.id} no aparece en {CATALOG.relative_to(ROOT)} (añádelo en docs/catalogo/scripts/)")


def test_python_plugins_have_tests(plugin):
    directory, _ = plugin
    if (directory / "__init__.py").exists():
        assert list((directory / "tests").glob("test_*.py")), "plugin Python sin tests/test_*.py"


def test_web_part_uses_only_shell_contract(plugin):
    """ la parte web existe y solo importa el contrato estable del shell (/js/plugins.js, webApi 1)."""
    directory, manifest = plugin
    if manifest.web is None:
        assert not (directory / "web").exists(), "hay web/ pero falta `web:` en plugin.yaml"
        return
    entry = directory / manifest.web.entry
    assert entry.is_file(), f"no existe {manifest.web.entry}"
    for js in (directory / "web").rglob("*.js"):
        imports = re.findall(r"""^\s*import\s[^'"]*['"]([^'"]+)['"]""", js.read_text(encoding="utf-8"), re.MULTILINE)
        bad = [i for i in imports if i != "/js/plugins.js" and not i.startswith("./")]
        assert not bad, f"{js.relative_to(PLUGINS)} importa módulos internos del shell: {bad}"
    assert "webApi: 1" in entry.read_text(encoding="utf-8")

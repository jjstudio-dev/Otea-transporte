import json
from pathlib import Path

import pytest

from dash_core.plugins.registry import ensure_plugins_package
from dash_core.testing import ReplayTransport, make_registry
from dash_core.testing import make_settings as _make_settings

ROOT = Path(__file__).parent
PLUGINS = ROOT / "plugins"

# Permite `from dt_plugins.<plugin>.<módulo> import …` en los tests de cada plugin
ensure_plugins_package(PLUGINS)


def fixture_json(rel: str):
    return json.loads((PLUGINS / rel).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Que nada de la instalación real (%LOCALAPPDATA%/DashTiempo: retention.yaml, plugins…) entre en los tests."""
    monkeypatch.setenv("DT_HOME", str(tmp_path / "dt-home"))


@pytest.fixture
def make_settings(tmp_path):
    def make(**kw):
        return _make_settings(tmp_path, **{"plugins_dir": PLUGINS, **kw})
    return make


@pytest.fixture
def full_app(make_settings):
    """App completa con todos los plugins reales y las APIs externas simuladas con sus replay.yaml."""
    from dash_api.main import create_app
    from dash_core.store import create_store

    settings = make_settings()
    store = create_store(settings)
    transport = ReplayTransport(PLUGINS)
    app = create_app(settings, make_registry(settings, transport, store=store))
    app.state.upstream_calls = transport.calls
    app.state.replay = transport
    yield app
    store.close()

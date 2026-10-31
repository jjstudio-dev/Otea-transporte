import textwrap
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dash_api.main import create_app
from dash_core.config import Settings
from dash_core.plugins import PluginRegistry

GOOD_CODE = """
from fastapi import APIRouter
from dash_core.plugins import Plugin

class P(Plugin):
    def register(self, ctx):
        r = APIRouter()
        @r.get("/ping")
        async def ping():
            return {"pong": ctx.plugin_id}
        ctx.add_router(r)
        async def tick():
            return 1
        ctx.add_task("tick", tick, schedule="*/5 * * * *")

def create_plugin():
    return P()
"""


def _manifest(pid: str, **extra) -> str:
    base = {"id": pid, "name": pid, "version": "1.0.0", "category": "demo"}
    base.update(extra)
    lines = []
    for k, v in base.items():
        lines.append(f"{k}: {v}" if not isinstance(v, str) else f"{k}: \"{v}\"")
    return "\n".join(lines) + "\n"


def make_plugin(root: Path, manifest: str, code: str = GOOD_CODE) -> str:
    dirname = f"p_{uuid.uuid4().hex[:10]}"  # nombre único: evita colisiones en sys.modules
    d = root / dirname
    d.mkdir(parents=True)
    (d / "plugin.yaml").write_text(manifest, encoding="utf-8")
    (d / "__init__.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return dirname


@pytest.fixture
def env(tmp_path):
    plugins = tmp_path / "plugins"
    secrets = tmp_path / "secrets"
    plugins.mkdir()
    secrets.mkdir()

    def settings(**kw) -> Settings:
        return Settings(plugins_dir=plugins, secrets_dir=secrets, data_dir=tmp_path / "data", scheduler="off",
                        connectivity_probes=[], **kw)

    return plugins, secrets, settings


def test_good_plugin_loads_and_mounts_routes(env):
    plugins, _, settings = env
    make_plugin(plugins, _manifest("good"))
    s = settings()
    reg = PluginRegistry(s).discover()
    assert reg.plugins["good"].status == "loaded"
    assert [t.name for t in reg.plugins["good"].ctx.tasks] == ["good.tick"]
    with TestClient(create_app(s, reg)) as client:
        assert client.get("/v1/x/good/ping").json() == {"pong": "good"}
        listed = client.get("/v1/plugins").json()
        assert listed["data"][0]["id"] == "good"
        assert listed["meta"]["total_count"] == 1


def test_broken_plugin_does_not_break_core(env):
    plugins, _, settings = env
    make_plugin(plugins, _manifest("good"))
    make_plugin(plugins, _manifest("broken"), code="raise RuntimeError('boom')\n")
    s = settings()
    reg = PluginRegistry(s).discover()
    assert reg.plugins["broken"].status == "error"
    assert "boom" in reg.plugins["broken"].error
    with TestClient(create_app(s, reg)) as client:
        assert client.get("/v1/health").status_code == 200
        assert client.get("/v1/x/good/ping").status_code == 200
        assert client.get("/v1/x/broken/ping").status_code == 404


def test_invalid_manifest_is_isolated(env):
    plugins, _, settings = env
    dirname = make_plugin(plugins, "id: BAD ID\nname: x\n")
    reg = PluginRegistry(settings()).discover()
    assert reg.plugins[dirname].status == "error"
    assert "plugin.yaml" in reg.plugins[dirname].error


def test_incompatible_core_api(env):
    plugins, _, settings = env
    make_plugin(plugins, _manifest("future", core_api=">=2.0"))
    reg = PluginRegistry(settings()).discover()
    assert reg.plugins["future"].status == "error"
    assert "incompatible" in reg.plugins["future"].error


def test_missing_python_extra_marks_needs_dependency(env):
    plugins, _, settings = env
    make_plugin(plugins, _manifest("extra") + "requires:\n  python_extras: [pyyaml, paquete-que-no-existe-dt]\n")
    make_plugin(plugins, _manifest("undeclared"), code="import modulo_que_no_existe_dt\n")
    make_plugin(plugins, _manifest("own"), code="from dt_plugins import submodulo_que_no_existe\n")
    s = settings()
    reg = PluginRegistry(s).discover()
    extra = reg.plugins["extra"].summary()
    assert extra["status"] == "needs_dependency" and extra["missing_packages"] == ["paquete-que-no-existe-dt"]
    assert extra["install_hint"] == "pip install paquete-que-no-existe-dt"
    assert reg.plugins["undeclared"].missing_packages == ("modulo_que_no_existe_dt",)
    assert reg.plugins["own"].status == "error"                       # módulo propio: fallo del plugin
    with TestClient(create_app(s, reg)) as client:
        assert client.get("/v1/x/extra/ping").status_code == 404


def test_missing_secret_marks_needs_key_and_hides_routes(env):
    plugins, secrets, settings = env
    make_plugin(plugins, _manifest("keyed") + "requires:\n  secrets: [demo_api_key]\n")
    s = settings()
    reg = PluginRegistry(s).discover()
    assert reg.plugins["keyed"].status == "needs_key"
    assert reg.plugins["keyed"].summary()["missing_secrets"] == ["demo_api_key"]
    with TestClient(create_app(s, reg)) as client:
        assert client.get("/v1/x/keyed/ping").status_code == 404


def test_secret_present_loads(env):
    plugins, secrets, settings = env
    make_plugin(plugins, _manifest("keyed2") + "requires:\n  secrets: [demo_api_key]\n")
    (secrets / "demo_api_key").write_text("abc\n", encoding="utf-8")
    reg = PluginRegistry(settings()).discover()
    assert reg.plugins["keyed2"].status == "loaded"


def test_disabled_and_duplicate(env):
    plugins, _, settings = env
    make_plugin(plugins, _manifest("off"))
    make_plugin(plugins, _manifest("dup"))
    make_plugin(plugins, _manifest("dup"))
    reg = PluginRegistry(settings(disabled_plugins=["off"])).discover()
    assert reg.plugins["off"].status == "disabled"
    assert reg.plugins["dup"].status == "loaded"
    assert any(k.startswith("dup@") and p.status == "error" for k, p in reg.plugins.items())


def test_ready_with_sqlite_store(env):
    _, _, settings = env
    s = settings()
    with TestClient(create_app(s, PluginRegistry(s).discover())) as client:
        r = client.get("/v1/ready")
    assert r.status_code == 200
    body = r.json()["data"]
    assert body["ready"] is True
    assert body["checks"]["store"]["backend"] == "sqlite"


def test_ready_503_when_store_fails(env):
    _, _, settings = env
    s = settings()
    app = create_app(s, PluginRegistry(s).discover())

    async def broken_ping():
        raise OSError("disco lleno")
    app.state.store.ping = broken_ping
    with TestClient(app) as client:
        r = client.get("/v1/ready")
    assert r.status_code == 503 and r.json()["data"]["checks"]["store"] == {"ok": False, "error": "OSError"}


def test_declarative_plugin_without_code(env):
    plugins, _, settings = env
    d = plugins / "decl"
    d.mkdir()
    (d / "plugin.yaml").write_text(
        "id: decl\nname: D\nversion: 1.0.0\ncategory: demo\n"
        "_anchor: &m {series_key: {value: k}, at: t, value: v}\n"
        "components:\n  - {id: c1, kind: series, schedule: '*/5 * * * *', request: {url: 'https://x.org/a'}, map: *m}\n"
        "tile_layers:\n  - {id: decl.l, title: L, group: base, kind: xyz, url: 'https://x.org/{z}/{x}/{y}.png',"
        " attribution: X}\n", encoding="utf-8")
    reg = PluginRegistry(settings()).discover()
    p = reg.plugins["decl"]
    assert p.status == "loaded", p.error
    assert [t.name for t in p.ctx.tasks] == ["decl.c1"]
    assert [layer.id for layer in p.ctx.layers] == ["decl.l"]

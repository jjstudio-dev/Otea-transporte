"""Plantilla `python tasks.py new-plugin`: lo generado carga, ingiere en replay y es conforme."""

import asyncio
import importlib.util
import inspect
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_plugin_conformance import _core_imports

from conftest import ROOT
from dash_core.testing import make_app, make_registry, make_settings

_spec = importlib.util.spec_from_file_location("new_plugin", ROOT / "tools" / "new_plugin.py")
new_plugin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(new_plugin)


def _run_generated_tests(path, tmp_path):
    spec = importlib.util.spec_from_file_location(f"generated_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    tests = [(n, f) for n, f in vars(mod).items() if n.startswith("test_") and callable(f)]
    assert tests
    for i, (_, fn) in enumerate(tests):
        kwargs = {"tmp_path": tmp_path / f"t{i}"} if "tmp_path" in inspect.signature(fn).parameters else {}
        for v in kwargs.values():
            v.mkdir()
        result = fn(**kwargs)
        if inspect.iscoroutine(result):
            asyncio.run(result)


@pytest.mark.parametrize("declarative", [False, True], ids=["python", "declarativo"])
def test_generated_plugin_loads_ingests_and_conforms(tmp_path, declarative):
    plugins = tmp_path / "plugins"
    pid = f"demo-{'decl' if declarative else 'py'}"
    target = new_plugin.create(pid, declarative=declarative, host="api.demo.org", category="hazards",
                               plugins_dir=plugins, catalog=False)
    assert (target / "__init__.py").exists() is not declarative

    settings = make_settings(tmp_path, plugins_dir=plugins)
    registry = make_registry(settings)
    assert registry.plugins[pid].status == "loaded", registry.plugins[pid].error
    with TestClient(make_app(settings, registry)) as client:
        for task in registry.tasks():
            client.portal.call(task.fn)
        summary = client.get("/v1/sources").json()["data"]["summary"]
    assert [s["last_status"] for s in summary if s["source"] == pid] == ["success"]
    assert not registry._http_transport.unmatched

    for py in target.rglob("*.py"):
        assert {m for _, m in _core_imports(py)} <= {"dash_core.sdk", "dash_core.testing"}
    _run_generated_tests(next((target / "tests").glob("test_*.py")), tmp_path)


def test_rejects_bad_id_and_existing_dir(tmp_path):
    with pytest.raises(ValueError):
        new_plugin.create("Mal_Id", declarative=True, host="a.org", category="demo", plugins_dir=tmp_path,
                          catalog=False)
    new_plugin.create("dup", declarative=True, host="a.org", category="demo", plugins_dir=tmp_path, catalog=False)
    with pytest.raises(FileExistsError):
        new_plugin.create("dup", declarative=True, host="a.org", category="demo", plugins_dir=tmp_path,
                          catalog=False)


def test_adds_catalog_entry(tmp_path):
    cat = tmp_path / "catalogo"
    (cat / "scripts").mkdir(parents=True)
    src = ROOT / "docs" / "catalogo"
    shutil.copy(src / "kit185_original.json", cat)
    script = Path(shutil.copy(src / "scripts" / "clasificar_kit185.py", cat / "scripts"))
    assert new_plugin.add_to_catalog("fuente-nueva", "Fuente Nueva", script=script) is True
    assert new_plugin.add_to_catalog("fuente-nueva", "Fuente Nueva", script=script) is False
    data = json.loads((cat / "fuentes_dash.json").read_text(encoding="utf-8"))
    assert "fuente-nueva" in {f["plugin"] for f in data["faltan_en_kit"]}

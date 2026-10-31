"""Ajustes, cobertura y activación de plugins."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dash_core.errors import ApiError
from dash_core.plugins import settings as ps
from dash_core.plugins.manifest import Coverage, PluginManifest, SettingSpec
from dash_core.testing import make_app, make_registry, make_settings

PLUGINS = Path(__file__).parents[1] / "plugins"
SPECS = {
    "radius_km": SettingSpec(type="number", label="Radio", default=50, min=5, max=200),
    "count": SettingSpec(type="integer", label="Cuántos", default=3, min=1, max=10),
    "on": SettingSpec(type="bool", label="Activo", default=True),
    "mode": SettingSpec(type="enum", label="Modo", default="a", options={"a": "A", "b": "B"}),
    "levels": SettingSpec(type="numbers", label="Umbrales", default=[1, 2, 3], length=3, min=0),
}


def test_validate_accepts_and_coerces():
    assert ps.validate(SPECS, {"radius_km": 80, "count": 4, "on": False, "mode": "b", "levels": [1, 5, 9]}) == \
        {"radius_km": 80.0, "count": 4, "on": False, "mode": "b", "levels": [1.0, 5.0, 9.0]}
    assert ps.validate(SPECS, {"radius_km": None}) == {}                 # null = volver al de por defecto


@pytest.mark.parametrize("bad", [
    {"nope": 1}, {"radius_km": 1}, {"radius_km": 500}, {"radius_km": "50"}, {"radius_km": True},
    {"count": 2.5}, {"on": "sí"}, {"mode": "z"}, {"levels": [1, 2]}, {"levels": [3, 2, 1]},
])
def test_validate_rejects(bad):
    with pytest.raises(ApiError) as e:
        ps.validate(SPECS, bad)
    assert e.value.status == 400


def test_merged_ignores_stale_saved_values():
    assert ps.merged(SPECS, {"radius_km": 70, "old_key": 1, "count": 999})["radius_km"] == 70
    assert ps.merged(SPECS, {"count": 999})["count"] == 3                # fuera de rango: el de por defecto


def test_coverage_contains():
    assert Coverage().contains(60, 100) is True
    box = Coverage(scope="bbox", bbox=[-2.65, 38.0, 0.65, 41.0])
    assert box.contains(39.47, -0.38) is True and box.contains(43.36, -8.4) is False
    c = Coverage(scope="countries", countries=["ES", "AD"])
    assert c.contains(0, 0, "es") is True and c.contains(0, 0, "PT") is False and c.contains(0, 0) is None
    with pytest.raises(ValueError):
        Coverage(scope="bbox", bbox=[1, 1, 0, 0])


def test_real_manifests_declare_valid_settings():
    saih = PluginManifest.from_file(PLUGINS / "saih" / "plugin.yaml")
    assert ps.defaults(saih.settings) == {"radius_km": 50, "rain_1h_mm": [30, 60, 90], "rain_12h_mm": [80, 150, 250],
                                          "spill_yellow_m": 2.0, "spill_orange_m": 0.5}
    for p in PLUGINS.glob("*/plugin.yaml"):
        m = PluginManifest.from_file(p)
        ps.validate(m.settings, {k: v for k, v in ps.defaults(m.settings).items() if v is not None})


def test_enabled_state_file(tmp_path):
    assert ps.desired_disabled(tmp_path) == set()
    assert ps.set_enabled(tmp_path, "saih", False) == {"saih"}
    assert ps.desired_disabled(tmp_path) == {"saih"}
    assert ps.set_enabled(tmp_path, "saih", True) == set()


def test_routes_and_restart(tmp_path):
    settings = make_settings(tmp_path, plugins_dir=PLUGINS)
    registry = make_registry(settings)
    with TestClient(make_app(settings, registry)) as c:
        r = c.get("/v1/admin/plugins/saih/settings").json()["data"]
        assert r["values"]["radius_km"] == 50 and r["schema"]["rain_1h_mm"]["length"] == 3
        bad = c.put("/v1/admin/plugins/saih/settings", json={"radius_km": 1000})
        assert bad.status_code == 400 and bad.json()["error"]["details"]["setting"] == "radius_km"
        ok = c.put("/v1/admin/plugins/saih/settings", json={"radius_km": 25, "rain_1h_mm": [20, 40, 60]}).json()["data"]
        assert ok["values"]["radius_km"] == 25 and ok["saved"] == {"radius_km": 25.0, "rain_1h_mm": [20.0, 40.0, 60.0]}
        opts = c.portal.call(registry.plugins["saih"].ctx.plugin_settings)
        assert opts["radius_km"] == 25 and opts["spill_orange_m"] == 0.5
        back = c.put("/v1/admin/plugins/saih/settings", json={"radius_km": None}).json()["data"]
        assert back["values"]["radius_km"] == 50 and "radius_km" not in back["saved"]
        off = c.put("/v1/admin/plugins/saih/enabled", json={"enabled": False}).json()["data"]
        assert off == {"id": "saih", "enabled_desired": False, "status": "loaded", "restart_pending": True,
                       "disabled_by_env": False}
        info = {p["id"]: p for p in c.get("/v1/plugins").json()["data"]}
        assert info["saih"]["restart_pending"] and info["saih"]["coverage"]["scope"] == "bbox"
        assert info["saih"]["has_settings"] and not info["mar"]["restart_pending"]
        assert c.get("/v1/admin/plugins/nope/settings").status_code == 404
    # Al «reiniciar» (registro nuevo) el plugin ya no carga
    again = make_registry(make_settings(tmp_path, plugins_dir=PLUGINS))
    assert again.plugins["saih"].status == "disabled"

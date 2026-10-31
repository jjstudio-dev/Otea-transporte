import pytest

from conftest import PLUGINS, fixture_json
from dash_core.declarative import extract, map_items, render_params, resolve
from dash_core.plugins.manifest import PluginManifest
from dash_core.secrets import SecretStore


def component(plugin_dir: str, comp_id: str) -> dict:
    m = PluginManifest.from_file(PLUGINS / plugin_dir / "plugin.yaml")
    return next(c for c in m.components if c["id"] == comp_id)


def test_resolve_and_extract():
    obj = {"a": {"b": [{"c": 1}, {"c": 2}]}, "t": 1792444298453, "k": "TC"}
    assert resolve(obj, "a.b[1].c") == 2
    assert resolve(obj, "a.b[5].c") is None
    assert resolve(obj, "x.y") is None
    assert extract(obj, {"path": "t", "format": "epoch_ms"}) == "2026-10-19T21:11:38Z"
    assert extract(obj, {"path": "k", "map": {"TC": "tropical_cyclone"}}) == "tropical_cyclone"
    assert extract(obj, {"path": "zz", "default": "other"}) == "other"
    assert extract(obj, {"template": "{k}-{a.b[0].c}"}) == "TC-1"


def test_render_params_secrets_and_time(tmp_path):
    secrets = SecretStore(tmp_path)
    (tmp_path / "k").write_text("abc")
    out = render_params({"key": "{secret:k}", "since": "{now-48h:iso}", "n": 5}, secrets)
    assert out["key"] == "abc" and out["since"].endswith("Z") and out["n"] == 5
    with pytest.raises(LookupError):
        render_params({"key": "{secret:missing}"}, secrets)


def test_usgs_real_fixture():
    payload = fixture_json("usgs_eq/fixtures/2.5_day.json")
    events, counts = map_items(component("usgs_eq", "day_m25"), payload, "usgs-eq")
    assert counts.read == 8 and counts.rejected == 0
    e = events[0]
    assert e.type == "earthquake" and e.external_id == "aka2026utctzh"
    assert e.started_at == "2026-10-19T21:11:38Z" and e.magnitude == 2.8 and e.depth_km == 12.6
    assert e.lat == 61.732 and e.lon == -146.171 and e.properties["place"].startswith("39 km S")


def test_emsc_real_fixture():
    payload = fixture_json("emsc_eq/fixtures/iberia.json")
    events, counts = map_items(component("emsc_eq", "iberia_48h"), payload, "emsc-eq")
    assert counts.read == 5 and counts.rejected == 0
    assert events[0].title == "M2.2 - PORTUGAL" and events[0].started_at == "2026-10-19T21:35:00Z"
    assert events[1].properties["authority"] == "IGN"


def test_eonet_real_fixture():
    events, _ = map_items(component("eonet", "open"), fixture_json("eonet/fixtures/open.json"), "eonet")
    assert events[0].type == "storm" and events[0].title == "Tropical Cyclone Wati"
    assert events[0].geometry["type"] == "Point" and events[0].magnitude_unit == "kts"


def test_gdacs_filters_centroids():
    events, counts = map_items(component("gdacs", "tc"), fixture_json("gdacs/fixtures/tc.json"), "gdacs")
    assert counts.read == 3 and len(events) == 3          # líneas y conos filtrados
    assert events[0].external_id.startswith("TC-") and events[0].type == "tropical_cyclone"
    assert events[0].properties["alert"] in ("Green", "Orange", "Red")


def test_swpc_kp_series():
    points, counts = map_items(component("swpc", "kp_3h"), fixture_json("swpc/fixtures/kp_3h.json"), "swpc")
    assert counts.rejected == 0 and len(points) == 12
    assert points[0].series_key == "swpc.kp" and points[0].at.endswith(":00:00Z")
    p1m, _ = map_items(component("swpc", "kp_1m"), fixture_json("swpc/fixtures/kp_1m.json"), "swpc")
    assert p1m[-1].series_key == "swpc.kp_1m" and p1m[-1].value is not None


def test_eonet_event_without_date_uses_geometry_dates():
    payload = fixture_json("eonet/fixtures/open.json")
    events, counts = map_items(component("eonet", "open"), payload, "eonet")
    assert counts.rejected == 0 and len(events) == len(payload["features"])
    ice = events[-1]
    assert ice.type == "ice" and ice.started_at.endswith("T00:00:00Z")


def test_extract_paths_first_non_null():
    assert extract({"a": None, "b": 2}, {"paths": ["a", "b"]}) == 2
    assert extract({}, {"paths": ["a", "b"], "default": 0}) == 0


def test_swpc_solar_wind_and_xrays():
    speed, _ = map_items(component("swpc", "solar_wind_speed"), fixture_json("swpc/fixtures/solar_wind_speed.json"),
                         "swpc")
    assert speed[0].series_key == "swpc.solar_wind_speed" and speed[0].value == 363_000 and speed[0].unit == "m/s"
    assert speed[0].at == "2026-10-20T19:18:00Z"
    bz, _ = map_items(component("swpc", "imf_bz"), fixture_json("swpc/fixtures/solar_wind_mag.json"), "swpc")
    assert (bz[0].series_key, bz[0].value, bz[0].unit) == ("swpc.imf_bz", -1.0, "nT")
    xr, counts = map_items(component("swpc", "xray_flux"), fixture_json("swpc/fixtures/xrays_6h.json"), "swpc")
    assert xr and counts.read == len(xr) == 20                      # solo el canal 0.1-0.8 nm (la mitad)
    assert all(1e-9 < p.value < 1e-3 and p.unit == "W/m2" for p in xr)

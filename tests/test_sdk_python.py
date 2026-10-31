"""Cliente Python de packages/sdk-python contra la app real."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dash_core.testing import make_api_key, make_app, make_registry

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "sdk-python"))
from dash_tiempo_client import DashTiempo, DashTiempoError  # noqa: E402

from conftest import PLUGINS  # noqa: E402


def test_python_client_end_to_end(make_settings):
    import importlib.util
    spec = importlib.util.spec_from_file_location("app_api_tests", PLUGINS / "app_api" / "tests" / "test_app_api.py")
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)

    settings = make_settings(auth="on", rate_limit_per_min=0)
    app = make_app(settings, make_registry(settings))
    with TestClient(app) as http:
        loc = http.portal.call(helpers._seed, app.state.store)
        token = http.portal.call(make_api_key, app.state.store, ["read:*", "export"])
        dt = DashTiempo("http://testserver", token, http=http)
        assert dt.summary(loc["id"])["now"]["temperature_2m"] == 18.5
        hist = dt.history(loc["id"], ["temperature_2m_max"], limit=10)
        assert len(hist["temperature_2m_max"]) == 30
        changes, cursor = dt.sync(["events"], limit=2)
        assert len(changes["events"]) == 5
        assert dt.sync(["events"], cursor)[0]["events"] == []
        csv_bytes = b"".join(dt.export("series", series_key="swpc.kp"))
        assert csv_bytes.decode().count("\n") == 5
        with pytest.raises(DashTiempoError) as exc:
            DashTiempo("http://testserver", "dt_mala", http=http).catalog()
        assert exc.value.status == 401 and exc.value.code == "UNAUTHENTICATED"

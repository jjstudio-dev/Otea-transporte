"""Caducidad de las API keys y avisos para renovarlas. Keys de prueba generadas aquí, nunca reales."""

import base64
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from dash_core import keys
from dash_core.keys import KeysWatch, fingerprint, key_alerts, key_status, keys_report

NOW = datetime(2026, 10, 21, 12, tzinfo=UTC)


def fake_jwt(**claims) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{enc({'alg': 'HS256'})}.{enc({'sub': 'prueba@example.org', **claims})}.firma"


def ts(days: float) -> int:
    return int((NOW + timedelta(days=days)).timestamp())


def test_status_sources_and_thresholds():
    assert key_status(None, now=NOW)["status"] == "missing"
    assert key_status("abc", now=NOW)["status"] == "unknown"
    jwt = key_status(fake_jwt(exp=ts(10)), now=NOW)
    assert (jwt["status"], jwt["expiry_source"], jwt["days_left"]) == ("warn", "jwt", 10)
    assert key_status(fake_jwt(exp=ts(2)), now=NOW)["status"] == "urgent"
    assert key_status(fake_jwt(exp=ts(-1)), now=NOW)["status"] == "expired"
    assert key_status(fake_jwt(exp=ts(60)), now=NOW)["status"] == "ok"
    est = key_status("abc", now=NOW, first_seen="2026-08-01T00:00:00Z", lifetime_days=90)
    assert (est["status"], est["expiry_source"], est["expires_at"]) == ("warn", "estimated", "2026-10-30T00:00:00Z")
    manual = key_status(fake_jwt(exp=ts(60)), now=NOW, manual_expiry="2026-10-22T23:59:00Z")
    assert (manual["status"], manual["expiry_source"]) == ("urgent", "manual")       # la manual manda


def test_fingerprint_never_contains_the_key():
    key = fake_jwt(exp=ts(5))
    assert len(fingerprint(key)) == 16 and fingerprint(key) not in key


class FakeSecrets:
    def __init__(self, values: dict) -> None:
        self.values = values

    def get(self, name):
        return self.values.get(name)


class FakeRegistry:
    def __init__(self, secrets: FakeSecrets) -> None:
        from dash_core.plugins.manifest import PluginManifest
        from dash_core.plugins.registry import LoadedPlugin
        m = PluginManifest.model_validate({
            "id": "demo", "name": "demo", "version": "1.0.0", "category": "weather",
            "requires": {"secrets": ["demo_key"]},
            "secrets_info": {"demo_key": {"label": "Demo", "renew_url": "https://example.org/key",
                                          "lifetime_days": 90}}})
        self.plugins = {"demo": LoadedPlugin("demo", "loaded", m)}
        self.secrets = secrets


async def test_alerts_follow_renewal(tmp_path):
    from dash_core.store import SQLiteStore
    store = SQLiteStore(tmp_path / "k.sqlite3")
    secrets = FakeSecrets({"demo_key": fake_jwt(exp=int((datetime.now(UTC) + timedelta(days=5)).timestamp()))})
    registry = FakeRegistry(secrets)
    try:
        assert await KeysWatch(registry, store)() == {"demo_key": "warn"}
        [alert] = await store.query_alerts()
        assert alert["source"] == "dash-keys" and alert["level"] == "yellow" and "Demo" in alert["headline"]
        assert "https://example.org/key" in alert["instruction"] and "eyJ" not in json.dumps(alert)
        secrets.values["demo_key"] = fake_jwt(exp=int((datetime.now(UTC) + timedelta(days=90)).timestamp()))
        assert await KeysWatch(registry, store)() == {"demo_key": "ok"}          # renovada: aviso retirado
        assert await store.query_alerts() == []
        # Una key sin fecha: se estima con lifetime_days desde que se vio por primera vez
        secrets.values["demo_key"] = "sin-fecha"
        [k] = await keys_report(registry, secrets, store, now=NOW)
        assert k["expiry_source"] == "estimated" and k["first_seen"] == "2026-10-21T12:00:00Z"
        await keys.set_manual_expiry(store, secrets, "demo_key", "2026-10-23T23:59:00Z")
        [k] = await keys_report(registry, secrets, store, now=NOW)
        assert (k["status"], k["expiry_source"]) == ("urgent", "manual")
        secrets.values["demo_key"] = "otra-key"                                     # cambia la key: fecha manual fuera
        [k] = await keys_report(registry, secrets, store, now=NOW)
        assert k["expiry_source"] == "estimated"
    finally:
        store.close()


def test_key_alert_texts():
    report = [{"name": "x", "label": None, "plugins": ["p"], "renew_url": None, "status": "expired",
               "expires_at": "2026-10-20T00:00:00Z", "days_left": -1, "expiry_source": "jwt"}]
    [a] = key_alerts(report, NOW)
    assert a.level == "red" and "caducó el 2026-10-20" in a.headline and a.expires == "2026-10-28T12:00:00Z"


def test_keys_routes(full_app, tmp_path):
    with TestClient(full_app) as client:
        body = client.get("/v1/keys").json()
        aemet = next(k for k in body["data"] if k["name"] == "aemet_api_key")
        assert aemet["status"] == "missing" and aemet["renew_url"].startswith("https://opendata.aemet.es/")
        assert aemet["lifetime_days"] == 90 and aemet["plugins"] == ["aemet"] and "value" not in aemet
        put = client.put("/v1/admin/keys/aemet_api_key/expiry", json={"expires_at": "2027-01-01"})
        assert put.status_code == 409                                               # aún no hay key
        assert client.put("/v1/admin/keys/nope/expiry", json={"expires_at": None}).status_code == 404


def test_cli_keys(tmp_path, monkeypatch, capsys):
    from dash_api import cli
    from dash_core.config import get_settings
    monkeypatch.setenv("DT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DT_SECRETS_DIR", str(tmp_path / "secrets"))
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "aemet_api_key").write_text(fake_jwt(exp=int(
        (datetime.now(UTC) + timedelta(days=2)).timestamp())), encoding="utf-8")
    get_settings.cache_clear()
    try:
        assert cli.main(["keys"]) == 1                                              # urgente: código 1
        assert "URGENTE" in capsys.readouterr().out
        assert cli.main(["keys", "set-expiry", "aemet_api_key", "2099-01-01"]) == 0
        assert cli.main(["keys"]) == 0 and "manual" in capsys.readouterr().out
        assert cli.main(["keys", "set-expiry", "aemet_api_key", "mañana"]) == 2
        assert cli.main(["keys", "set-expiry", "nope", "auto"]) == 2
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("bad", ["", "a.b", "a.%%%.c"])
def test_unreadable_keys_are_unknown(bad):
    assert key_status(bad or None, now=NOW)["status"] in ("missing", "unknown")

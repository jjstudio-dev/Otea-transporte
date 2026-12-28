"""CLI `dash-tiempo`: dueño y API keys sobre un almacén temporal."""

import asyncio
import io

import pytest

from dash_api import cli
from dash_api.security import check_owner_password
from dash_core.auth import hash_token
from dash_core.config import get_settings
from dash_core.store import SQLiteStore


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DT_SECRETS_DIR", str(tmp_path / "secrets"))
    get_settings.cache_clear()
    yield tmp_path / "data" / "dash.sqlite3"
    get_settings.cache_clear()


def _store(path):
    return SQLiteStore(path)


def test_apikey_create_list_revoke(env, capsys):
    assert cli.main(["apikey", "create", "movil", "-s", "read:weather", "-s", "stream", "--rate", "60"]) == 0
    out = capsys.readouterr().out
    token = out.strip().splitlines()[-1]
    assert token.startswith("dt_") and len(token) > 40
    s = _store(env)
    key = asyncio.run(s.find_api_key(hash_token(token)))
    s.close()
    assert key["scopes"] == ["read:weather", "stream"] and key["rate_per_min"] == 60

    assert cli.main(["apikey", "list"]) == 0
    listed = capsys.readouterr().out
    assert "movil" in listed and token not in listed
    assert cli.main(["apikey", "revoke", key["id"]]) == 0
    assert cli.main(["apikey", "revoke", key["id"]]) == 1
    assert cli.main(["apikey", "create", "x", "-s", "root"]) == 1


def test_set_password_from_stdin(env, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("una-contraseña-larga\n"))
    assert cli.main(["user", "set-password", "--password-stdin"]) == 0
    s = _store(env)
    assert asyncio.run(check_owner_password(s, "una-contraseña-larga"))
    s.close()
    monkeypatch.setattr("sys.stdin", io.StringIO("corta\n"))
    assert cli.main(["user", "set-password", "--password-stdin"]) == 1


def test_serve_refuses_insecure_bind(env, monkeypatch):
    monkeypatch.setenv("DT_AUTH", "off")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="DT_AUTH=off"):
        cli.main(["serve", "--host", "0.0.0.0"])


def test_version(capsys):
    assert cli.main(["version"]) == 0
    assert "core_api" in capsys.readouterr().out


def test_init_doctor_backup_restore_cycle(env, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DT_USER_PLUGINS_DIR", str(tmp_path / "home" / "plugins"))
    monkeypatch.setenv("DT_CONNECTIVITY_PROBES", "[]")
    get_settings.cache_clear()
    assert cli.main(["init"]) == 0
    assert (tmp_path / "home" / "config" / ".env").exists() and env.exists()

    s = _store(env)
    from dash_core.store import Observation
    asyncio.run(s.upsert_observations([Observation("om", "reanalysis", "c:1.00,1.00", "t2m",
                                                   f"2026-01-01T{h:02d}:00:00Z", float(h)) for h in range(24)]))
    before = asyncio.run(s.stats())
    s.close()

    assert cli.main(["backup", "--keep", "2"]) == 0
    backups = sorted((env.parent / "backups").glob("dash-*.sqlite3"))
    assert len(backups) == 1
    capsys.readouterr()
    assert cli.main(["doctor", "--offline"]) == 0
    report = capsys.readouterr().out
    assert "copias de seguridad" in report and "íntegra" in report and "[ERROR]" not in report

    for f in env.parent.glob("dash.sqlite3*"):        # se pierden los datos…
        f.unlink()
    assert cli.main(["restore", str(backups[0])]) == 2       # sin --yes no hace nada
    assert cli.main(["restore", str(backups[0]), "--yes"]) == 0
    s = _store(env)
    after = asyncio.run(s.stats())
    s.close()
    assert {k: after[k] for k in after if k != "bytes"} == {k: before[k] for k in before if k != "bytes"}

    for n in range(3):                                # rotación: se conservan las 2 más recientes
        backups[0].with_name(f"dash-20200101T00000{n}Z.sqlite3").write_bytes(backups[0].read_bytes())
    assert cli.main(["backup", "--keep", "2"]) == 0
    left = sorted(f.name for f in (env.parent / "backups").glob("dash-*.sqlite3"))
    assert len(left) == 2 and not {"dash-20200101T000000Z.sqlite3", "dash-20200101T000001Z.sqlite3"} & set(left)


def test_doctor_notes_synced_data_folder_without_error(tmp_path, monkeypatch, capsys):
    synced = tmp_path / "SynologyDrive" / "proyecto" / "data"
    synced.mkdir(parents=True)
    monkeypatch.setenv("DT_DATA_DIR", str(synced))
    monkeypatch.setenv("DT_SECRETS_DIR", str(tmp_path / "secrets"))
    get_settings.cache_clear()
    try:
        assert cli.main(["doctor", "--offline"]) == 0          # informativo, no es un error
        out = capsys.readouterr().out
        assert "synologydrive" in out and "copia backups/" in out and "[ERROR]" not in out
    finally:
        get_settings.cache_clear()


def test_restore_rejects_damaged_copy(env, tmp_path, capsys):
    bad = tmp_path / "rota.sqlite3"
    bad.write_bytes(b"esto no es una base sqlite" * 100)
    assert cli.main(["restore", str(bad), "--yes"]) == 1


def test_plugin_list(env, capsys):
    assert cli.main(["plugin", "list"]) == 0
    assert "open-meteo" in capsys.readouterr().out


def test_db_copy_sqlite_to_sqlite(env, tmp_path, capsys):
    from dash_core.store import Observation

    src = _store(env)
    loc = asyncio.run(src.add_location(name="Valencia", lat=39.47, lon=-0.38))
    asyncio.run(src.upsert_observations([Observation("om", "reanalysis", loc["site_key"], "t2m",
                                                     f"2026-01-01T{h:02d}:00:00Z", float(h)) for h in range(5)]))
    src.close()
    target = tmp_path / "copia.sqlite3"
    assert cli.main(["db", "copy", "--from", "sqlite", "--to", f"sqlite:{target}", "--dry-run"]) == 0
    assert not target.exists() or _count(target) == 0
    assert cli.main(["db", "copy", "--from", "sqlite", "--to", f"sqlite:{target}", "--batch", "2"]) == 0
    out = capsys.readouterr().out
    assert "copia completa y verificada" in out and "observations" in out
    assert _count(target) == 5
    assert cli.main(["db", "copy", "--from", "sqlite", "--to", f"sqlite:{target}"]) == 1   # destino con datos
    assert "--yes" in capsys.readouterr().err
    assert cli.main(["db", "copy", "--from", "sqlite", "--to", f"sqlite:{target}", "--yes"]) == 0
    assert _count(target) == 5                                                               # sin duplicar
    assert cli.main(["db", "copy", "--from", "sqlite", "--to", "sqlite"]) == 2
    assert cli.main(["db", "copy", "--from", "sqlite", "--to", f"sqlite:{target}", "--yes",
                     "--tables", "nope"]) == 2


def _count(path) -> int:
    s = _store(path)
    try:
        return asyncio.run(s.count_rows("observations"))
    finally:
        s.close()


def test_collect_arranca_y_para_sin_web(env, monkeypatch, capsys):
    """`collect` levanta plugins y planificador con el ciclo de la API, sin servidor HTTP."""
    async def parar():
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_esperar_parada", parar)
    monkeypatch.setattr("dash_core.scheduler.InProcessScheduler.start", lambda self: None)
    assert cli.main(["collect"]) == 0
    assert "recolectando sin web" in capsys.readouterr().out

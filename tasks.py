"""Tareas del proyecto (sustituye al Makefile; funciona igual en Windows, Linux y el Synology).

Uso: python tasks.py <tarea>
  init     crea secrets/db_password.txt y .env si no existen
  dev      dash completo sin Docker (dash-tiempo serve: SQLite + planificador interno) → http://127.0.0.1:8000
  doctor   dash-tiempo doctor: comprueba rutas, base de datos, disco, plugins, seguridad y red
  backup   dash-tiempo backup: copia en caliente de la base
  dev-reload  igual, con recarga automática (poco fiable en unidades sincronizadas)
  dev-replay  dash sin red: las fuentes responden con fixtures/replay.yaml; datos en un directorio temporal
  smoke    recorre los endpoints de la API contra el servidor en marcha
  ui       recorre la web en Chromium headless (errores JS + capturas en data/ui_shots)
  up       construye y arranca el stack (docker compose)
  down     para el stack (conserva datos)
  logs     sigue los logs
  ps       estado de los servicios
  test     tests unitarios (sin BD)
  live     tests contra APIs reales
  lint     ruff
  openapi  regenera docs/api/openapi.v1.json (contrato de /v1; avisa si hay cambios incompatibles)
  schemas  regenera packages/schemas/*.schema.json (esquemas canónicos de /v1/ingest)
  version <X.Y.Z>  cambia la versión en pyproject.toml (va antes de etiquetar)
  new-plugin <id> [--declarative] [--host H]   esqueleto de plugin conforme (fixture, replay, tests, catálogo)
"""

import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent
COMPOSE = ["docker", "compose", "-f", str(ROOT / "infrastructure" / "compose.yaml"), "--env-file", str(ROOT / ".env")]
PY = sys.executable


def run(cmd: list[str], env: dict[str, str] | None = None) -> int:
    print("+", " ".join(cmd))
    return subprocess.call(cmd, cwd=ROOT, env={**os.environ, **env} if env else None)


# Envoltorio de desarrollo sobre la CLI `dash-tiempo`: mismos ajustes DT_* que en una instalación
DEV = [PY, "-m", "dash_api.cli", "serve"]


def dev_replay() -> int:
    data = Path(tempfile.mkdtemp(prefix="dash-replay-"))
    print(f"modo replay: sin red; datos en {data}")
    return run(DEV, env={"DT_HTTP_REPLAY": "fixtures", "DT_HTTP_REPLAY_SHIFT": "1", "DT_DATA_DIR": str(data),
                         "DT_SECRETS_DIR": str(data / "secrets")})


def init() -> int:
    sec = ROOT / "secrets" / "db_password.txt"
    sec.parent.mkdir(exist_ok=True)
    if not sec.exists():
        sec.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        print(f"creado {sec}")
    env = ROOT / ".env"
    if not env.exists():
        shutil.copy(ROOT / ".env.example", env)
        print(f"creado {env}")
    return 0


def version() -> int:
    """Cambia la versión del paquete; la etiqueta `vX.Y.Z` debe coincidir."""
    new = sys.argv[2] if len(sys.argv) > 2 else ""
    if not re.fullmatch(r"\d+\.\d+\.\d+", new):
        print("uso: python tasks.py version X.Y.Z")
        return 2
    path = ROOT / "pyproject.toml"
    text, n = re.subn(r'(?m)^(version = ")[^"]+', rf"\g<1>{new}", path.read_text(encoding="utf-8"), count=1)
    if not n:
        print("no encuentro la versión en pyproject.toml")
        return 1
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"pyproject.toml: {new}")
    return 0


TASKS = {
    "init": init,
    "up": lambda: init() or run([*COMPOSE, "up", "-d", "--build"]),
    "down": lambda: run([*COMPOSE, "down"]),
    "logs": lambda: run([*COMPOSE, "logs", "-f", "--tail", "200"]),
    "ps": lambda: run([*COMPOSE, "ps"]),
    "dev": lambda: run(DEV),
    "dev-replay": dev_replay,
    "doctor": lambda: run([PY, "-m", "dash_api.cli", "doctor", *sys.argv[2:]]),
    "backup": lambda: run([PY, "-m", "dash_api.cli", "backup"]),
    # La recarga automática no es fiable sobre unidades sincronizadas (Synology Drive): reinicia a mano si falla
    "dev-reload": lambda: run([PY, "-m", "uvicorn", "dash_api.devserver:dev_factory", "--factory", "--reload",
                               "--reload-dir", "packages", "--reload-dir", "services", "--reload-dir", "plugins",
                               "--host", "127.0.0.1", "--port", "8000"]),
    "smoke": lambda: run([PY, str(ROOT / "tools" / "smoke_api.py")]),
    "ui": lambda: run([PY, str(ROOT / "tools" / "ui_check.py")]),
    "test": lambda: run([PY, "-m", "pytest", "-q"]),
    "live": lambda: run([PY, "-m", "pytest", "-q", "-m", "live"]),
    "lint": lambda: run([PY, "-m", "ruff", "check", "."]),
    "openapi": lambda: run([PY, str(ROOT / "tools" / "openapi_snapshot.py"), *sys.argv[2:]]),
    "new-plugin": lambda: run([PY, str(ROOT / "tools" / "new_plugin.py"), *sys.argv[2:]]),
    "version": version,
    "schemas": lambda: run([PY, str(ROOT / "tools" / "gen_schemas.py")]),
}
TAKES_ARGS = {"openapi", "new-plugin", "doctor", "version"}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in TASKS or (len(sys.argv) > 2 and sys.argv[1] not in TAKES_ARGS):
        print(__doc__)
        sys.exit(2)
    sys.exit(TASKS[sys.argv[1]]())

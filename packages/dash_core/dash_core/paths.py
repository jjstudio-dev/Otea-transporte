"""Rutas por sistema operativo y recursos del paquete.

Por defecto los datos viven **fuera** de las carpetas sincronizadas (SQLite en WAL se corrompe en
Synology Drive, OneDrive, Dropbox…):
- Windows: %LOCALAPPDATA%\\DashTiempo\\{data,secrets,config,plugins}
- Linux: $XDG_DATA_HOME/dash-tiempo (por defecto ~/.local/share/dash-tiempo)
- macOS: ~/Library/Application Support/DashTiempo
- Docker: DT_DATA_DIR=/app/data (lo fija la imagen)

Compatibilidad con una copia del repositorio: si en el directorio actual ya existen data/, secrets/ o
plugins/, se usan esos (y `dash-tiempo doctor` avisa si están en una carpeta sincronizada).
"""

import importlib.util
import os
import sys
from pathlib import Path

APP_WIN = "DashTiempo"
APP_UNIX = "dash-tiempo"
SYNCED_MARKERS = ("synologydrive", "synology drive", "onedrive", "dropbox", "google drive", "googledrive",
                  "icloud", "icloud drive", "nextcloud", "owncloud", "pcloud", "mega", "seafile", "box sync")


def app_root() -> Path:
    if override := os.environ.get("DT_HOME"):
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_WIN
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_WIN
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_UNIX


def _package_dir(name: str) -> Path | None:
    spec = importlib.util.find_spec(name)
    if spec is None or not spec.submodule_search_locations:
        return None
    for location in spec.submodule_search_locations:
        if Path(location).is_dir():
            return Path(location)
    return None


def bundled_plugins_dir() -> Path | None:
    """Plugins integrados que viajan en la wheel (dash_tiempo_plugins)."""
    return _package_dir("dash_tiempo_plugins")


def bundled_web_dir() -> Path | None:
    """Web estática que viaja en la wheel (dash_tiempo_web)."""
    return _package_dir("dash_tiempo_web")


def _has_plugins(path: Path) -> bool:
    return path.is_dir() and any(path.glob("*/plugin.yaml"))


def default_plugins_dir() -> Path:
    local = Path("plugins")
    return local if _has_plugins(local) else (bundled_plugins_dir() or local)


def default_data_dir() -> Path:
    return Path("data") if Path("data").is_dir() else app_root() / "data"


def default_secrets_dir() -> Path:
    if Path("secrets").is_dir():
        return Path("secrets")
    if Path("/run/secrets").is_dir():
        return Path("/run/secrets")
    return app_root() / "secrets"


def config_dir() -> Path:
    return app_root() / "config"


def user_plugins_dir() -> Path:
    """Carpeta para tus propios plugins, además de los integrados."""
    return app_root() / "plugins"


def synced_folder(path: Path) -> str | None:
    """Nombre del servicio de sincronización si la ruta cae dentro de una carpeta sincronizada."""
    resolved = str(Path(path).resolve()).lower().replace("\\", "/")
    parts = resolved.split("/")
    for marker in SYNCED_MARKERS:
        if any(part == marker or part.startswith(marker + " ") or part.startswith(marker + "-") for part in parts):
            return marker
    return None

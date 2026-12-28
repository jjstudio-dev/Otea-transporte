from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import __version__, paths


class Settings(BaseSettings):
    """Configuración del core. Variables de entorno con prefijo DT_ (ver .env.example)."""

    # .env del directorio de configuración del usuario y, encima, el del directorio actual
    model_config = SettingsConfigDict(env_prefix="DT_", env_file=(paths.config_dir() / ".env", ".env"),
                                      extra="ignore")

    env: str = "dev"
    version: str = __version__

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "dash"
    db_user: str = "dash"
    db_password: str = "dash"
    db_password_file: Path | None = None

    redis_url: str = "redis://localhost:6379/0"
    # Carpeta de pg_dump/pg_restore para las copias de PostgreSQL (si no están en el PATH)
    pg_bin: Path | None = None

    # Rutas (dash_core.paths): fuera de carpetas sincronizadas salvo copia del repositorio
    plugins_dir: Path = Field(default_factory=paths.default_plugins_dir)
    user_plugins_dir: Path | None = Field(default_factory=paths.user_plugins_dir)
    disabled_plugins: list[str] = []
    secrets_dir: Path = Field(default_factory=paths.default_secrets_dir)

    # Almacén de historial: sqlite (dev, Windows, off-grid ligero) o postgres (TimescaleDB)
    storage_backend: str = "sqlite"
    data_dir: Path = Field(default_factory=paths.default_data_dir)
    # Planificador: inprocess (dev: dentro de la API), arq (worker aparte) u off (tests)
    scheduler: str = "inprocess"
    # Bus: auto = Redis Streams si el planificador es arq (API y worker separados); si no, en proceso
    bus: str = "auto"
    # Retención de posiciones en SQLite (días; 0 = sin límite). En TimescaleDB se guarda todo.
    sqlite_track_retention_days: int = 30
    # Retención por tabla: retention.yaml; si no se indica, se busca en config_dir y en data_dir
    retention_file: Path | None = None

    # Modo replay sin red: "fixtures" responde a todas las peticiones salientes con los
    # fixtures/replay.yaml de los plugins. Para CI, demos y pruebas de la web sin Internet.
    http_replay: str | None = None
    http_replay_shift: bool = False  # dev-replay: fixtures con fecha desplazadas a hoy

    # Seguridad. bind: dirección en la que escucha la API (la usan `serve` y el arranque).
    # auth: auto = obligatoria salvo en loopback; on = siempre; off = desactivada (solo se admite en loopback).
    bind: str = "127.0.0.1"
    port: int = 8000
    auth: Literal["auto", "on", "off"] = "auto"
    # Peticiones por minuto de cada API key salvo que la key tenga su propio límite (0 = sin límite)
    rate_limit_per_min: int = 600
    # Contraseña inicial del dueño: solo se usa si todavía no hay ninguna (después manda la guardada)
    password: str | None = Field(default=None, repr=False)
    # Minutos desde el arranque en los que la web deja crear la primera contraseña (0 = nunca)
    setup_window_min: int = 30
    session_hours: int = 720
    # Orígenes web propios que pueden llamar a la API desde el navegador (CORS); vacío = ninguno
    cors_origins: list[str] = []

    # Conectividad: sondas ligeras; lista vacía = sin monitor (siempre "online")
    connectivity_probes: list[str] = ["https://www.google.com/generate_204", "https://cloudflare.com/cdn-cgi/trace"]
    connectivity_interval_s: int = 60

    # Operación (E7): copias diarias de SQLite (se guardan backup_keep; 0 = sin copias automáticas),
    # logs (text | json) con rotación a fichero opcional y tamaño máximo de una petición
    backup_keep: int = 7
    backup_cron: str = "30 3 * * *"
    log_format: Literal["text", "json"] = "text"
    log_file: Path | None = None
    log_level: str = "INFO"
    max_body_bytes: int = 10 * 1024 * 1024

    # Contacto que viaja en el User-Agent (lo exigen MET Norway, Nominatim, Wikipedia…)
    contact: str = "admin@localhost"

    @property
    def all_plugins_dirs(self) -> list[Path]:
        """Plugins integrados y, si existe y es otra carpeta, la de plugins del usuario."""
        dirs = [self.plugins_dir]
        extra = self.user_plugins_dir
        if extra and extra.is_dir() and extra.resolve() != self.plugins_dir.resolve():
            dirs.append(extra)
        return dirs

    @property
    def auth_enabled(self) -> bool:
        from .auth import is_loopback
        return self.auth == "on" or (self.auth == "auto" and not is_loopback(self.bind))

    def check_security(self) -> None:
        """ nunca se arranca escuchando fuera de loopback sin autenticación."""
        from .auth import is_loopback
        if self.auth == "off" and not is_loopback(self.bind):
            raise RuntimeError(f"DT_AUTH=off solo se admite escuchando en loopback (DT_BIND={self.bind!r}). "
                               "Activa la autenticación o escucha en 127.0.0.1.")

    @property
    def resolved_db_password(self) -> str:
        if self.db_password_file and self.db_password_file.exists():
            return self.db_password_file.read_text(encoding="utf-8").strip()
        return self.db_password

    @property
    def db_dsn(self) -> str:
        pwd = quote(self.resolved_db_password, safe="")
        return f"postgresql://{self.db_user}:{pwd}@{self.db_host}:{self.db_port}/{self.db_name}"

    @property
    def user_agent(self) -> str:
        return f"Otea/{self.version} (+{self.contact})"


@lru_cache
def get_settings() -> Settings:
    return Settings()

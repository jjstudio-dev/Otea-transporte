from pathlib import Path
from typing import Any, Literal

import yaml
from packaging.specifiers import SpecifierSet
from packaging.version import Version
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Category = Literal[
    "weather", "imagery", "grids", "storms", "tracking", "city", "hazards",
    "space", "energy", "receiver", "tool", "notifier", "demo", "service",
]
Network = Literal["internet", "lan", "device", "none"]
OfflineMode = Literal["cached", "full", "none"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provides(_Strict):
    connectors: list[str] = []
    layers: list[str] = []
    grids: list[str] = []
    routes: bool = False
    widgets: list[str] = []
    tools: list[str] = []
    # Scope que exigen las rutas del plugin en /v1/x/<id>. Sin declarar: read:plugins
    route_scope: str | None = None

    @field_validator("route_scope")
    @classmethod
    def _valid_route_scope(cls, v: str | None) -> str | None:
        from ..auth import valid_scope
        if v is not None and not valid_scope(v):
            raise ValueError(f"route_scope desconocido: {v!r}")
        return v


class SecretInfo(_Strict):
    """Ayuda para renovar una key (core_api 1.10): se muestra en Fuentes y en los avisos."""
    label: str | None = None
    renew_url: str | None = None
    lifetime_days: int | None = None      # si la key no lleva fecha (JWT exp), se estima desde que se guardó
    notes: str | None = None


class Requires(_Strict):
    secrets: list[str] = []
    network: Network = "internet"
    devices: list[str] = []
    python_extras: list[str] = []


class Permissions(_Strict):
    allowed_hosts: list[str] = []
    # Hosts (subconjunto de allowed_hosts) a los que se permite http plano, solo para organismos públicos que no
    # sirven https (core_api 1.13). El resto de hosts sigue exigiendo https.
    plain_http_hosts: list[str] = []
    # Acceso al almacén: none = sin ctx.store; read = vista de solo lectura; write = completo
    store: Literal["none", "read", "write"] = "write"

    @model_validator(mode="after")
    def _plain_http_in_allowed(self) -> "Permissions":
        extra = {h.lower() for h in self.plain_http_hosts} - {h.lower() for h in self.allowed_hosts}
        if extra:
            raise ValueError(f"plain_http_hosts debe estar dentro de allowed_hosts: {sorted(extra)}")
        return self


class SettingSpec(_Strict):
    """Un ajuste de un plugin (core_api 1.12).

    Se edita en Ajustes → Addons y el plugin lo lee con `ctx.plugin_settings()`.
    """
    type: Literal["number", "integer", "bool", "enum", "string", "numbers"]
    label: str
    help: str | None = None
    default: Any = None
    min: float | None = None          # number/integer/numbers: valor mínimo; string: longitud mínima
    max: float | None = None
    options: dict[str, str] | None = None   # enum: {valor: etiqueta}
    unit: str | None = None
    length: int | None = None         # numbers: cuántos valores (p. ej. 3 umbrales amarillo/naranja/rojo)


class Coverage(_Strict):
    """Dónde tiene datos el plugin: la web avisa si no cubre ninguna ubicación vigilada."""
    scope: Literal["global", "countries", "bbox"] = "global"
    countries: list[str] = []         # ISO 3166-1 alfa-2 (ES, AD, PT…)
    bbox: list[float] | None = None   # oeste, sur, este, norte
    label: str | None = None          # p. ej. "Cuenca del Júcar"

    @field_validator("bbox")
    @classmethod
    def _bbox4(cls, v: list[float] | None) -> list[float] | None:
        if v is not None and (len(v) != 4 or v[0] >= v[2] or v[1] >= v[3]):
            raise ValueError("bbox: [oeste, sur, este, norte]")
        return v

    def contains(self, lat: float, lon: float, country: str | None = None) -> bool | None:
        """¿Cubre el punto? None si no se puede saber (países sin el país de la ubicación)."""
        if self.scope == "global":
            return True
        if self.scope == "bbox" and self.bbox:
            w, s, e, n = self.bbox
            return w <= lon <= e and s <= lat <= n
        if self.scope == "countries":
            return None if not country else country.upper() in {c.upper() for c in self.countries}
        return True


class Web(_Strict):
    """Parte web del plugin: módulo ES servido en /v1/plugins/<id>/web/ (contrato webApi 1)."""

    entry: str = "web/index.js"

    @field_validator("entry")
    @classmethod
    def _valid_entry(cls, v: str) -> str:
        if not v.startswith("web/") or not v.endswith(".js") or ".." in v or "\\" in v:
            raise ValueError("web.entry debe ser un .js dentro de web/ (p. ej. web/index.js)")
        return v


class PluginManifest(_Strict):
    """Contenido de plugin.yaml."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,48}$")
    name: str
    version: str
    core_api: str = ">=1.0,<2.0"
    category: Category
    description: str = ""
    provides: Provides = Provides()
    requires: Requires = Requires()
    secrets_info: dict[str, SecretInfo] = {}
    permissions: Permissions = Permissions()
    offline: OfflineMode = "none"
    license_policies: list[str] = []
    attribution: str | None = None
    # Plugins declarativos (sin código): ver dash_core.declarative
    components: list[dict] = []
    # Capas de mapa servidas por el proxy de teselas (campos de dash_core.layers.LayerSpec)
    tile_layers: list[dict] = []
    # Parte web en tiempo de ejecución
    web: Web | None = None
    # TTL de frescura por producto: {producto | fuente/producto: {fresh: s, stale: s}}
    freshness: dict[str, dict[str, int]] = {}
    # Ajustes editables y cobertura (core_api 1.12)
    settings: dict[str, SettingSpec] = {}
    coverage: Coverage = Coverage()

    @field_validator("version")
    @classmethod
    def _valid_version(cls, v: str) -> str:
        Version(v)
        return v

    @field_validator("core_api")
    @classmethod
    def _valid_spec(cls, v: str) -> str:
        SpecifierSet(v)
        return v

    def compatible_with(self, core_api_version: str) -> bool:
        return Version(core_api_version) in SpecifierSet(self.core_api)

    @classmethod
    def from_file(cls, path: Path) -> "PluginManifest":
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        # Claves que empiezan por '_' son anclas YAML auxiliares (&map, &props…), no campos del manifiesto
        return cls.model_validate({k: v for k, v in data.items() if not str(k).startswith("_")})

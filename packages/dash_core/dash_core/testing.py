"""Kit de pruebas para plugins y transporte de reproducción sin red.

Lo pueden importar los tests de los plugins junto con `dash_core.sdk`. Las respuestas simuladas de
cada plugin se declaran en `plugins/<id>/fixtures/replay.yaml`:

    routes:
      - host: api.example.org          # obligatorio
        path: /v1/datos                # prefijo de la ruta (por defecto "/")
        suffix: .json                  # opcional: final de la ruta, p. ej. índice frente a datos
        query: {formato: json, k: null}  # valor exacto, o null = el parámetro debe existir
        fixture: datos.json            # fichero de fixtures/ (.json se sirve como JSON; el resto, como texto)
      - host: api.example.org
        status: 404                    # respuesta en línea en lugar de fichero
        json: {message: "sin eventos"}
      - host: tiles.example.org
        builtin: png_1px               # tesela PNG transparente de 1×1
      - host: api.example.org
        path: /v1/prevision
        fixture: prevision.json
        shift: true                    # fixture con fecha: se desplaza a hoy si el transporte lo pide

Gana la primera regla que coincide (plugins en orden alfabético, reglas en orden del fichero).
Una petición sin regla recibe 599 y queda registrada en `ReplayTransport.unmatched`.

Con `ReplayTransport(..., shift=True)` (DT_HTTP_REPLAY_SHIFT=1, lo usa `tasks.py dev-replay`), las reglas
con `shift: true` mueven todas sus fechas ISO un número entero de días para que la más antigua caiga
hoy (UTC). Así la previsión de la fixture sigue siendo "futura" cualquier día. Los tests no lo activan.
"""

import json
import logging
import re
import struct
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import yaml

from .bus import InProcessBus
from .cache import TTLCache
from .config import Settings
from .declarative import map_items
from .http import SafeHttpClient
from .layers import LayerSpec, default_time, upstream_url  # noqa: F401 - para los tests de capas
from .plugins.base import CoreContext
from .plugins.manifest import PluginManifest
from .plugins.registry import PluginRegistry
from .secrets import SecretStore
from .store import SQLiteStore, Store

log = logging.getLogger("dash_core.replay")

REPLAY_FILE = "replay.yaml"
UNMATCHED_STATUS = 599


def _png_1px() -> bytes:
    """PNG RGBA de 1×1 totalmente transparente, generado para que sea siempre válido."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" * 5)) + chunk(b"IEND", b""))


PNG_1PX = _png_1px()
BUILTINS: dict[str, tuple[bytes, str]] = {"png_1px": (PNG_1PX, "image/png")}


# ------------------------------------------------------------------ fixtures
def load_fixture(plugin_dir: Path | str, name: str) -> Any:
    """Contenido de `plugins/<id>/fixtures/<name>`: JSON decodificado si termina en .json; si no, texto."""
    path = Path(plugin_dir) / "fixtures" / name
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else text


def _manifest_raw(plugin_dir: Path | str) -> dict:
    return yaml.safe_load((Path(plugin_dir) / "plugin.yaml").read_text(encoding="utf-8")) or {}


def map_component(plugin_dir: Path | str, component_id: str, payload: Any, source: str | None = None):
    """Aplica el mapeo del componente declarativo `component_id` a `payload`: (registros, IngestResult)."""
    raw = _manifest_raw(plugin_dir)
    component = next((c for c in raw.get("components", []) if c["id"] == component_id), None)
    if component is None:
        raise KeyError(f"{Path(plugin_dir).name}: no hay componente {component_id!r}")
    return map_items(component, payload, source or raw["id"])


def load_layers(plugin_dir: Path | str) -> dict[str, LayerSpec]:
    """Capas `tile_layers` del manifiesto, validadas como LayerSpec (para probar URL y hora por defecto)."""
    return {spec["id"]: LayerSpec(**spec) for spec in _manifest_raw(plugin_dir).get("tile_layers", [])}


# ------------------------------------------------------------------ replay
_ISO_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})(.*)$")


def _dates(obj: Any):
    if isinstance(obj, str):
        m = _ISO_DATE.match(obj)
        if m:
            try:
                yield date.fromisoformat(m.group(1))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _dates(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _dates(v)


def shift_dates(obj: Any, days: int) -> Any:
    """Copia de `obj` con cada texto que empieza por AAAA-MM-DD movido `days` días (la hora se conserva)."""
    if isinstance(obj, str):
        m = _ISO_DATE.match(obj)
        if m:
            try:
                return (date.fromisoformat(m.group(1)) + timedelta(days=days)).isoformat() + m.group(2)
            except ValueError:
                return obj
        return obj
    if isinstance(obj, dict):
        return {k: shift_dates(v, days) for k, v in obj.items()}
    if isinstance(obj, list):
        return [shift_dates(v, days) for v in obj]
    return obj


def shift_to_today(obj: Any, today: date | None = None) -> Any:
    first = min(_dates(obj), default=None)
    if first is None:
        return obj
    return shift_dates(obj, ((today or date.today()) - first).days)


@dataclass
class ReplayRoute:
    plugin_dir: Path
    host: str
    path: str = "/"
    suffix: str = ""
    query: dict[str, str | None] = field(default_factory=dict)
    fixture: str | None = None
    status: int = 200
    json_body: Any = None
    builtin: str | None = None
    content_type: str | None = None
    shift: bool = False

    @classmethod
    def from_dict(cls, plugin_dir: Path, raw: dict) -> "ReplayRoute":
        unknown = set(raw) - {"host", "path", "suffix", "query", "fixture", "status", "json", "builtin",
                              "content_type", "shift"}
        if unknown:
            raise ValueError(f"{plugin_dir.name}/{REPLAY_FILE}: claves desconocidas {sorted(unknown)}")
        if sum(k in raw for k in ("fixture", "json", "builtin")) != 1:
            raise ValueError(f"{plugin_dir.name}/{REPLAY_FILE}: cada regla lleva fixture, json o builtin "
                             f"(regla {raw.get('host')}{raw.get('path', '')})")
        if raw.get("builtin") and raw["builtin"] not in BUILTINS:
            raise ValueError(f"builtin desconocido: {raw['builtin']!r}")
        query = {k: (None if v is None else str(v)) for k, v in (raw.get("query") or {}).items()}
        return cls(plugin_dir=plugin_dir, host=raw["host"].lower(), path=raw.get("path", "/"),
                   suffix=raw.get("suffix", ""), query=query,
                   fixture=raw.get("fixture"), status=int(raw.get("status", 200)), json_body=raw.get("json"),
                   builtin=raw.get("builtin"), content_type=raw.get("content_type"),
                   shift=bool(raw.get("shift", False)))

    @property
    def fixture_path(self) -> Path | None:
        return self.plugin_dir / "fixtures" / self.fixture if self.fixture else None

    def matches(self, request: httpx.Request) -> bool:
        url = request.url
        if url.host != self.host or not url.path.startswith(self.path) or not url.path.endswith(self.suffix):
            return False
        return all((k in url.params) if v is None else (url.params.get(k) == v) for k, v in self.query.items())

    def respond(self, *, shift: bool = False) -> httpx.Response:
        if self.builtin:
            body, ctype = BUILTINS[self.builtin]
            return httpx.Response(self.status, content=body, headers={"content-type": ctype})
        if self.fixture is None:
            return httpx.Response(self.status, json=self.json_body)
        path = self.fixture_path
        if path.suffix == ".json" and not self.content_type:
            body = json.loads(path.read_text(encoding="utf-8"))
            return httpx.Response(self.status, json=shift_to_today(body) if shift and self.shift else body)
        return httpx.Response(self.status, content=path.read_bytes(),
                              headers={"content-type": self.content_type or "text/plain; charset=utf-8"})


def load_replay_routes(plugin_dir: Path) -> list[ReplayRoute]:
    path = Path(plugin_dir) / "fixtures" / REPLAY_FILE
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [ReplayRoute.from_dict(Path(plugin_dir), r) for r in raw.get("routes", [])]


class ReplayTransport(httpx.MockTransport):
    """Responde a las peticiones salientes con las fixtures declaradas en los replay.yaml de los plugins."""

    def __init__(self, plugins_dirs: Path | str | Iterable[Path | str], *, record: list | None = None,
                 shift: bool = False):
        dirs = [Path(plugins_dirs)] if isinstance(plugins_dirs, (str, Path)) else [Path(d) for d in plugins_dirs]
        self.routes: list[ReplayRoute] = []
        for base in dirs:
            for plugin_dir in sorted(p.parent for p in base.glob("*/plugin.yaml")):
                self.routes += load_replay_routes(plugin_dir)
        self.calls: list[httpx.Request] = record if record is not None else []
        self.unmatched: list[str] = []
        self.shift = shift
        super().__init__(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        for route in self.routes:
            if route.matches(request):
                return route.respond(shift=self.shift)
        target = f"{request.url.host}{request.url.path}"
        self.unmatched.append(target)
        log.warning("replay: sin fixture para %s %s", request.method, request.url)
        return httpx.Response(UNMATCHED_STATUS, json={"error": f"sin fixture de replay para {target}"})


# ------------------------------------------------------------------ fábricas para tests
def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    """Settings aislados: datos y secretos en tmp_path, planificador apagado."""
    base: dict[str, Any] = dict(secrets_dir=tmp_path / "secrets", data_dir=tmp_path / "data", scheduler="off",
                                connectivity_probes=[], user_plugins_dir=None)
    base.update(overrides)
    return Settings(**base)


def make_store(tmp_path: Path) -> Store:
    return SQLiteStore(tmp_path / "test.sqlite3")


def make_registry(settings: Settings, transport: httpx.AsyncBaseTransport | None = None, *,
                  store: Store | None = None) -> PluginRegistry:
    """Registro con los plugins de settings.plugins_dir; por defecto, red sustituida por el replay."""
    transport = transport or ReplayTransport(settings.all_plugins_dirs)
    return PluginRegistry(settings, http_transport=transport, store=store, bus=InProcessBus(),
                          cache=TTLCache()).discover()


def make_app(settings: Settings, registry: PluginRegistry | None = None):
    """App FastAPI completa (rutas genéricas + las de los plugins) para usar con TestClient."""
    from dash_api.main import create_app  # import diferido: el core no depende del servicio API
    return create_app(settings, registry or make_registry(settings))


def make_ctx(plugin_dir: Path | str, tmp_path: Path, transport: httpx.AsyncBaseTransport | None = None, *,
             store: Store | None = None) -> CoreContext:
    """CoreContext de un único plugin, con su lista de hosts permitidos, almacén temporal y replay."""
    plugin_dir = Path(plugin_dir)
    manifest = PluginManifest.from_file(plugin_dir / "plugin.yaml")
    settings = make_settings(tmp_path, plugins_dir=plugin_dir.parent)
    http = SafeHttpClient(manifest.permissions.allowed_hosts, settings.user_agent,
                          allow_plain_http=manifest.requires.network in ("lan", "device"),
                          plain_http_hosts=manifest.permissions.plain_http_hosts,
                          transport=transport or ReplayTransport([plugin_dir.parent]))
    return CoreContext(manifest=manifest, settings=settings, secrets=SecretStore(settings.secrets_dir), http=http,
                       log=logging.getLogger(f"plugin.{manifest.id}"), store=store or make_store(tmp_path),
                       bus=InProcessBus(), cache=TTLCache())


async def make_api_key(store: Store, scopes: list[str], name: str = "test") -> str:
    """Crea una API key con esos scopes y devuelve el token (para probar rutas con autenticación)."""
    from .auth import hash_token, new_token
    token = new_token()
    await store.add_api_key(name=name, token_hash=hash_token(token), scopes=scopes)
    return token

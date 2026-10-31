import importlib
import logging
import sys
import types
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, entry_points, version
from pathlib import Path
from typing import Literal

from .. import CORE_API_VERSION
from ..config import Settings
from ..http import SafeHttpClient
from ..secrets import SecretStore
from .base import CoreContext, Plugin
from .manifest import PluginManifest

log = logging.getLogger("dash_core.plugins")

ENTRY_POINT_GROUP = "dashtiempo.plugins"
PLUGINS_PACKAGE = "dt_plugins"
# needs_device queda reservado para los plugins de hardware local (off-grid)
Status = Literal["loaded", "needs_key", "needs_device", "needs_dependency", "error", "disabled"]


def missing_packages(names: list[str]) -> list[str]:
    """Distribuciones de `requires.python_extras` que no están instaladas (nombres de pip)."""
    out = []
    for name in names:
        try:
            version(name)
        except PackageNotFoundError:
            out.append(name)
    return out


def install_hint(packages: list[str]) -> str | None:
    return f"pip install {' '.join(packages)}" if packages else None


def ensure_plugins_package(plugins_dir: Path) -> None:
    """Expone los plugins locales como `dt_plugins.<directorio>` (lo usan el registro y los tests)."""
    pkg = sys.modules.get(PLUGINS_PACKAGE)
    if pkg is None:
        pkg = types.ModuleType(PLUGINS_PACKAGE)
        pkg.__path__ = []
        sys.modules[PLUGINS_PACKAGE] = pkg
    path = str(plugins_dir.resolve())
    if path not in pkg.__path__:
        pkg.__path__.append(path)


@dataclass
class LoadedPlugin:
    id: str
    status: Status
    manifest: PluginManifest | None = None
    plugin: Plugin | None = None
    ctx: CoreContext | None = None
    error: str | None = None
    origin: str = ""
    missing_packages: tuple[str, ...] = ()

    @property
    def active(self) -> bool:
        """Activo = sus rutas y tareas se montan."""
        return self.status == "loaded"

    def summary(self) -> dict:
        m = self.manifest
        return {
            "id": self.id,
            "status": self.status,
            "error": self.error,
            "origin": self.origin,
            "name": m.name if m else None,
            "version": m.version if m else None,
            "category": m.category if m else None,
            "description": m.description if m else None,
            "network": m.requires.network if m else None,
            "offline": m.offline if m else None,
            "provides": m.provides.model_dump() if m else None,
            "attribution": m.attribution if m else None,
            "tasks": [{"name": t.name, "schedule": t.schedule} for t in (self.ctx.tasks if self.ctx else [])],
            "layers": [layer.id for layer in (self.ctx.layers if self.ctx else [])],
            "missing_secrets": self._missing_secrets(),
            "missing_packages": list(self.missing_packages),
            "install_hint": install_hint(list(self.missing_packages)),
            "web_entry": self.web_entry,
            "coverage": m.coverage.model_dump() if m else None,
            "has_settings": bool(m and m.settings),
        }

    @property
    def web_dir(self) -> Path | None:
        """Carpeta web/ de un plugin cargado desde directorio (los de entry points aún no sirven web)."""
        if not (self.manifest and self.manifest.web) or self.origin.startswith("entry_point:") or not self.origin:
            return None
        return Path(self.origin) / "web"

    @property
    def web_entry(self) -> str | None:
        if not self.active or self.web_dir is None:
            return None
        return f"/v1/plugins/{self.id}/{self.manifest.web.entry}"

    def _missing_secrets(self) -> list[str]:
        if not (self.manifest and self.ctx):
            return []
        return [s for s in self.manifest.requires.secrets if not self.ctx.secrets.has(s)]


class PluginRegistry:
    """Descubre, valida y registra plugins. Un plugin roto nunca tumba el core."""

    def __init__(self, settings: Settings, *, http_transport=None, store=None, bus=None, cache=None):
        self.settings = settings
        self.secrets = SecretStore(settings.secrets_dir)
        self.plugins: dict[str, LoadedPlugin] = {}
        if http_transport is None and settings.http_replay:
            http_transport = self._replay_transport(settings)
        self._http_transport = http_transport  # inyectable en tests
        self.store = store
        self.bus = bus
        self.cache = cache
        # Desactivados desde Ajustes → Addons; se suman a DT_DISABLED_PLUGINS al arrancar
        from .settings import desired_disabled
        self._desired_disabled = desired_disabled(settings.data_dir)

    @staticmethod
    def _replay_transport(settings: Settings):
        if settings.http_replay != "fixtures":
            raise ValueError(f"DT_HTTP_REPLAY={settings.http_replay!r} no válido; usa 'fixtures'")
        from ..ratelimit import set_replay
        from ..testing import ReplayTransport  # diferido: testing importa este módulo
        set_replay(True)  # sin cuota real que proteger: los limitadores no esperan
        log.warning("MODO REPLAY: sin red; las fuentes responden con fixtures/replay.yaml de %s",
                    settings.plugins_dir)
        return ReplayTransport(settings.all_plugins_dirs, shift=settings.http_replay_shift)

    # ---------- descubrimiento ----------
    def discover(self) -> "PluginRegistry":
        for plugins_dir in self.settings.all_plugins_dirs:
            if plugins_dir.is_dir():
                for manifest_path in sorted(plugins_dir.glob("*/plugin.yaml")):
                    self._load_from_dir(manifest_path.parent)
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            self._load_entry_point(ep)
        return self

    def _load_from_dir(self, directory: Path) -> None:
        fallback_id = directory.name
        try:
            manifest = PluginManifest.from_file(directory / "plugin.yaml")
        except Exception as exc:  # noqa: BLE001 - cualquier fallo del manifiesto aísla el plugin
            self._fail(fallback_id, f"plugin.yaml inválido: {exc}", origin=str(directory))
            return
        if not self._precheck(manifest, origin=str(directory)):
            return
        try:
            if (manifest.components or manifest.tile_layers) and not (directory / "__init__.py").exists():
                from .declarative_plugin import DeclarativePlugin
                self._register(manifest, DeclarativePlugin(), origin=str(directory))
                return
            module = self._import_dir(manifest.id, directory)
            factory = getattr(module, "create_plugin", None)
            if factory is None:
                raise AttributeError("falta create_plugin() en __init__.py")
            self._register(manifest, factory(), origin=str(directory))
        except ModuleNotFoundError as exc:
            if not exc.name or exc.name.split(".")[0] in (PLUGINS_PACKAGE, "dash_core"):
                # un módulo propio o del core que no existe es un fallo del plugin, no una librería que falte
                self._fail(manifest.id, f"{type(exc).__name__}: {exc}", manifest=manifest, origin=str(directory))
            else:
                # Librería que no se declaró en python_extras: mismo estado, con lo que hay que instalar
                self._needs_dependency(manifest, [exc.name.split(".")[0]], origin=str(directory))
        except Exception as exc:  # noqa: BLE001
            self._fail(manifest.id, f"{type(exc).__name__}: {exc}", manifest=manifest, origin=str(directory))

    def _load_entry_point(self, ep) -> None:
        try:
            plugin = ep.load()()
            manifest: PluginManifest = plugin.manifest
        except Exception as exc:  # noqa: BLE001
            self._fail(ep.name, f"{type(exc).__name__}: {exc}", origin=f"entry_point:{ep.value}")
            return
        if self._precheck(manifest, origin=f"entry_point:{ep.value}"):
            try:
                self._register(manifest, plugin, origin=f"entry_point:{ep.value}")
            except Exception as exc:  # noqa: BLE001
                self._fail(manifest.id, f"{type(exc).__name__}: {exc}", manifest=manifest)

    @staticmethod
    def _import_dir(plugin_id: str, directory: Path):
        if not directory.name.isidentifier():
            raise ImportError(f"El directorio del plugin debe ser un identificador Python: {directory.name!r}")
        ensure_plugins_package(directory.parent)
        module_name = f"{PLUGINS_PACKAGE}.{directory.name}"
        try:
            return importlib.import_module(module_name)
        except Exception:
            for name in [m for m in sys.modules if m == module_name or m.startswith(module_name + ".")]:
                sys.modules.pop(name, None)
            raise

    # ---------- validación y registro ----------
    def _precheck(self, manifest: PluginManifest, *, origin: str) -> bool:
        if manifest.id in self.plugins:
            self._fail(f"{manifest.id}@{origin}", f"id duplicado: {manifest.id}", manifest=manifest, origin=origin)
            return False
        if manifest.id in self.settings.disabled_plugins or manifest.id in self._desired_disabled:
            self.plugins[manifest.id] = LoadedPlugin(manifest.id, "disabled", manifest, origin=origin)
            return False
        if not manifest.compatible_with(CORE_API_VERSION):
            self._fail(manifest.id, f"core_api {manifest.core_api} incompatible con {CORE_API_VERSION}",
                       manifest=manifest, origin=origin)
            return False
        missing = missing_packages(manifest.requires.python_extras)
        if missing:
            self._needs_dependency(manifest, missing, origin=origin)
            return False
        return True

    def _needs_dependency(self, manifest: PluginManifest, packages: list[str], *, origin: str) -> None:
        log.warning("plugin %s sin cargar: faltan librerías (%s)", manifest.id, install_hint(packages))
        self.plugins[manifest.id] = LoadedPlugin(manifest.id, "needs_dependency", manifest, origin=origin,
                                                 error=f"faltan librerías: {', '.join(packages)}",
                                                 missing_packages=tuple(packages))

    def _register(self, manifest: PluginManifest, plugin: Plugin, *, origin: str) -> None:
        http = SafeHttpClient(
            manifest.permissions.allowed_hosts,
            self.settings.user_agent,
            allow_plain_http=manifest.requires.network in ("lan", "device"),
            plain_http_hosts=manifest.permissions.plain_http_hosts,
            transport=self._http_transport,
        )
        ctx = CoreContext(
            manifest=manifest, settings=self.settings, secrets=self.secrets, http=http,
            log=logging.getLogger(f"plugin.{manifest.id}"),
            store=self.store_for(manifest), bus=self.bus, cache=self.cache, directory=self.directory,
        )
        plugin.register(ctx)
        for task in ctx.tasks:
            task.network = manifest.requires.network
        from ..layers import LayerSpec
        for spec in manifest.tile_layers:
            ctx.add_layer(LayerSpec(**spec))
        missing = [s for s in manifest.requires.secrets if not self.secrets.has(s)]
        status: Status = "needs_key" if missing else "loaded"
        self.plugins[manifest.id] = LoadedPlugin(manifest.id, status, manifest, plugin, ctx, origin=origin)
        log.info("plugin %s %s (%s)", manifest.id, manifest.version, status)

    def _fail(self, plugin_id: str, error: str, *, manifest: PluginManifest | None = None, origin: str = "") -> None:
        log.error("plugin %s no cargado: %s", plugin_id, error)
        self.plugins[plugin_id] = LoadedPlugin(plugin_id, "error", manifest, error=error, origin=origin)

    def store_for(self, manifest: PluginManifest):
        """El almacén que ve un plugin según permissions.store."""
        if self.store is None or manifest.permissions.store == "none":
            return None
        if manifest.permissions.store == "read":
            from ..store.readonly import ReadOnlyStore
            return ReadOnlyStore(self.store)
        return self.store

    def directory(self) -> list[dict]:
        """Lo público de cada plugin (sin secretos): para catálogos y avisos de licencia."""
        out = []
        for p in sorted(self.plugins.values(), key=lambda x: x.id):
            m = p.manifest
            out.append({"id": p.id, "status": p.status, "name": m.name if m else None,
                        "category": m.category if m else None, "attribution": m.attribution if m else None,
                        "license_policies": list(m.license_policies) if m else [],
                        "offline": m.offline if m else None})
        return out

    def attach(self, store=None, bus=None, cache=None) -> None:
        """Conecta almacén, bus y caché (create_app) respetando los permisos de cada plugin."""
        self.store, self.bus, self.cache = store or self.store, bus or self.bus, cache or self.cache
        policy = self.freshness_policy()
        for p in self.plugins.values():
            if p.ctx:
                p.ctx.store = self.store_for(p.manifest)
                p.ctx.bus, p.ctx.cache, p.ctx.freshness_policy = self.bus, self.cache, policy

    # ---------- ciclo de vida ----------
    def active(self) -> list[LoadedPlugin]:
        return [p for p in self.plugins.values() if p.active]

    def tasks(self) -> list:
        return [t for p in self.active() for t in p.ctx.tasks]

    def layers(self) -> dict:
        return {layer.id: (layer, p.ctx) for p in self.active() for layer in p.ctx.layers}

    def freshness_policy(self):
        from ..freshness import FreshnessPolicy
        return FreshnessPolicy.from_manifests(p.manifest for p in self.plugins.values() if p.manifest)

    def capability(self, name: str):
        for p in self.active():
            if name in p.ctx.capabilities:
                return p.ctx.capabilities[name]
        return None

    async def startup(self) -> None:
        if self.bus:
            for p in self.active():
                for topic, handler in p.ctx.subscriptions:
                    self.bus.subscribe(topic, handler)
        for p in self.active():
            try:
                await p.plugin.startup(p.ctx)
            except Exception as exc:  # noqa: BLE001
                p.status, p.error = "error", f"startup: {type(exc).__name__}: {exc}"
                log.exception("startup de %s falló", p.id)

    async def shutdown(self) -> None:
        for p in self.plugins.values():
            if p.plugin and p.ctx:
                try:
                    await p.plugin.shutdown()
                finally:
                    await p.ctx.http.aclose()

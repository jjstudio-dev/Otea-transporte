import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter

from ..config import Settings
from ..http import SafeHttpClient
from ..secrets import SecretStore
from .manifest import PluginManifest

if TYPE_CHECKING:
    from ..bus import Bus
    from ..cache import TTLCache
    from ..layers import LayerSpec
    from ..store import IngestResult, Store

TaskFn = Callable[[], Awaitable[Any]]


@dataclass
class TaskSpec:
    name: str              # nombre global: "<plugin-id>.<nombre>"
    fn: TaskFn
    schedule: str | None   # cron de 5 campos, UTC
    run_on_start: bool = False
    network: str = "internet"  # la del manifiesto: el planificador salta las de internet si no hay conexión


class IngestRun:
    """Contador que una tarea va rellenando; el contexto lo guarda en ingest_runs al terminar."""

    def __init__(self) -> None:
        from ..store import IngestResult
        self.result: IngestResult = IngestResult()
        self.calls = 0
        self.status = "success"

    def add(self, result: "IngestResult") -> None:
        self.result.add(result)


def publish_ingest(bus: "Bus", source: str, product: str, status: str, result: "IngestResult") -> None:
    """Temas del bus tras una ingesta correcta (catálogo: docs/api/bus_topics.md)."""
    r = result
    bus.publish("ingest.finished", {"source": source, "product": product, "status": status, "read": r.read,
                                    "accepted": r.accepted, "updated": r.updated, "duplicates": r.duplicates,
                                    "rejected": r.rejected})
    events: dict[tuple[str, str], list[dict]] = {}
    alerts: dict[str, list[dict]] = {}
    for c in r.changes:
        if c["kind"] == "event":
            events.setdefault((c["type"], c["op"]), []).append({"source": c["source"],
                                                                 "external_id": c["external_id"]})
        elif c["kind"] == "series":
            bus.publish(f"series.{c['series_key']}.appended", {"source": source, "series_key": c["series_key"],
                                                               "region": c["region"], "count": c["count"]})
        elif c["kind"] == "track":
            bus.publish("tracks.updated", {"source": source, "object_type": c["object_type"], "count": c["count"]})
        elif c["kind"] == "alert":
            alerts.setdefault(c["op"], []).append({k: c[k] for k in ("source", "external_id", "severity", "level",
                                                                     "hazard")})
    for (etype, op), items in events.items():
        bus.publish(f"events.{etype}.{op}", {"source": source, "type": etype, "items": items})
    for op, items in alerts.items():
        bus.publish(f"alerts.{op}", {"source": source, "items": items})


@dataclass
class CoreContext:
    """Lo único del core que un plugin puede tocar."""

    manifest: PluginManifest
    settings: Settings
    secrets: SecretStore
    http: SafeHttpClient
    log: logging.Logger
    store: "Store | None" = None
    bus: "Bus | None" = None
    cache: "TTLCache | None" = None
    routers: list[APIRouter] = field(default_factory=list)
    tasks: list[TaskSpec] = field(default_factory=list)
    layers: list["LayerSpec"] = field(default_factory=list)
    frame_resolvers: dict[str, Callable[[], Any]] = field(default_factory=dict)
    capabilities: dict[str, Callable[..., Any]] = field(default_factory=dict)
    subscriptions: list[tuple[str, Callable]] = field(default_factory=list)
    router_scopes: dict[int, str] = field(default_factory=dict)
    # Inyectados por el registro (core_api 1.4): política de frescura y directorio de plugins
    freshness_policy: Any = None
    directory: Callable[[], list[dict]] | None = None

    @property
    def plugin_id(self) -> str:
        return self.manifest.id

    def add_router(self, router: APIRouter, *, scope: str | None = None) -> None:
        """Se monta en /v1/x/<plugin-id>. `scope` sustituye a provides.route_scope para este router."""
        self.routers.append(router)
        if scope is not None:
            from ..auth import valid_scope
            if not valid_scope(scope):
                raise ValueError(f"scope desconocido: {scope!r}")
            self.router_scopes[id(router)] = scope

    async def freshness(self, sources: list[str], product: str | None = None) -> dict:
        """Frescura real de fuentes de cualquier plugin: {fuente: Freshness}."""
        from ..freshness import FreshnessPolicy, evaluate
        summary = await self.store.source_summary() if self.store else []
        return evaluate(summary, self.freshness_policy or FreshnessPolicy(), sources, product=product)

    def add_task(self, name: str, fn: TaskFn, schedule: str | None = None, *, run_on_start: bool = False) -> None:
        self.tasks.append(TaskSpec(name=f"{self.plugin_id}.{name}", fn=fn, schedule=schedule,
                                   run_on_start=run_on_start))

    def add_layer(self, layer: "LayerSpec", *, frames: Callable[[], Any] | None = None) -> None:
        """`frames` (core_api 1.9): corrutina sin argumentos que devuelve la lista de LayerFrame
        de una capa `time: frames`. El core la cachea `frames_ttl_s` y valida cada `?frame=` contra ella."""
        if (layer.time == "frames") != (frames is not None):
            raise ValueError(f"capa {layer.id}: time: frames necesita frames=, y frames= solo vale con time: frames")
        layer.plugin_id = self.plugin_id
        self.layers.append(layer)
        if frames is not None:
            self.frame_resolvers[layer.id] = frames

    async def plugin_settings(self) -> dict[str, Any]:
        """Ajustes del plugin (core_api 1.12): los de `settings:` en plugin.yaml con lo que guardó el dueño
        en Ajustes → Addons encima. Se leen en cada uso: un cambio vale sin reiniciar."""
        from .settings import kv_key, merged
        saved = await self.store.kv_get(kv_key(self.plugin_id)) if self.store else None
        return merged(self.manifest.settings, saved)

    def provide(self, capability: str, fn: Callable[..., Any]) -> None:
        """Servicios que el core expone de forma genérica (p. ej. 'geocode')."""
        self.capabilities[capability] = fn

    def subscribe(self, topic: str, handler: Callable) -> None:
        self.subscriptions.append((topic, handler))

    @asynccontextmanager
    async def ingest(self, source: str, product: str, trigger: str = "schedule"):
        """Registra una ejecución de ingesta (contadores, estado, error) en ingest_runs."""
        run = IngestRun()
        run_id = await self.store.start_run(source, product, trigger) if self.store else None
        try:
            yield run
        except Exception as exc:
            if run_id is not None:
                await self.store.finish_run(run_id, run.result, status="failed", calls=run.calls,
                                            error=f"{type(exc).__name__}: {exc}")
            raise
        else:
            status = "partial" if run.result.rejected else run.status
            if run_id is not None:
                await self.store.finish_run(run_id, run.result, status=status, calls=run.calls)
            self._publish_ingest(source, product, status, run.result)

    def _publish_ingest(self, source: str, product: str, status: str, result: "IngestResult") -> None:
        if self.bus is not None:
            publish_ingest(self.bus, source, product, status, result)


class Plugin:
    """Clase base. Un plugin expone `create_plugin() -> Plugin` en su __init__.py."""

    def register(self, ctx: CoreContext) -> None:  # declara componentes; sin E/S
        pass

    async def startup(self, ctx: CoreContext) -> None:
        pass

    async def shutdown(self) -> None:
        pass

"""Bus de eventos. Catálogo de temas: docs/api/bus_topics.md.

Los plugins reaccionan a hechos del core o de otros plugins sin acoplarse. `Bus` es el contrato y hay
dos implementaciones:
- `InProcessBus` (modo dev, Windows, off-grid ligero): todo en el mismo proceso.
- `RedisStreamsBus` (perfil timescale, API y worker separados): un stream de Redis por tema.

Los temas admiten comodines al suscribirse (`events.*`, `*`). Un handler que falla se registra y no
afecta a los demás.
"""

import asyncio
import fnmatch
import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, runtime_checkable

log = logging.getLogger("dash_core.bus")
Handler = Callable[[Any], Awaitable[None]]


@runtime_checkable
class Bus(Protocol):
    def subscribe(self, topic: str, handler: Handler) -> None: ...
    def unsubscribe(self, topic: str, handler: Handler) -> None: ...
    def publish(self, topic: str, payload: Any) -> list[asyncio.Task]: ...
    async def drain(self) -> None: ...


class InProcessBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)
        self._tasks: set[asyncio.Task] = set()

    def subscribe(self, topic: str, handler: Handler) -> None:
        self._subs[topic].append(handler)

    def unsubscribe(self, topic: str, handler: Handler) -> None:
        if handler in self._subs.get(topic, []):
            self._subs[topic].remove(handler)

    def handlers(self, topic: str) -> list[Handler]:
        return [h for pattern, hs in self._subs.items()
                if pattern == topic or (any(c in pattern for c in "*?[") and fnmatch.fnmatchcase(topic, pattern))
                for h in hs]

    def publish(self, topic: str, payload: Any) -> list[asyncio.Task]:
        tasks = []
        for handler in self.handlers(topic):
            task = asyncio.create_task(self._run(topic, handler, payload))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            tasks.append(task)
        return tasks

    @staticmethod
    async def _run(topic: str, handler: Handler, payload: Any) -> None:
        try:
            await handler(payload)
        except Exception:  # noqa: BLE001
            log.exception("handler de %s falló", topic)

    async def drain(self) -> None:
        """Espera a los handlers en curso (tests y apagado ordenado)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


# Compatibilidad (core_api 1.x): el nombre histórico sigue funcionando
EventBus = InProcessBus


class RedisStreamsBus(InProcessBus):
    """Publica cada evento en el stream `dt:bus` de Redis (con su tema) y entrega a los suscriptores locales.

    Los handlers locales reciben lo publicado en este proceso y lo que llega de otros procesos
    (p. ej., el worker publica `ingest.finished` y la API lo empuja por `/v1/stream`). Un único stream
    permite suscribirse con comodines (`events.*`): el filtrado por tema se hace en cada proceso.
    """

    STREAM = "dt:bus"

    def __init__(self, redis, *, maxlen: int = 10_000, block_ms: int = 5000, origin: str | None = None):
        super().__init__()
        self._redis = redis
        self._maxlen = maxlen
        self._block_ms = block_ms
        self._origin = origin or f"p{id(self):x}"
        self._last_id = "$"
        self._reader: asyncio.Task | None = None

    def publish(self, topic: str, payload: Any) -> list[asyncio.Task]:
        body = json.dumps({"origin": self._origin, "topic": topic, "payload": payload}, default=str)
        task = asyncio.create_task(self._redis.xadd(self.STREAM, {"data": body}, maxlen=self._maxlen,
                                                    approximate=True))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return [task, *super().publish(topic, payload)]

    async def _read_once(self) -> None:
        for _stream, entries in await self._redis.xread({self.STREAM: self._last_id}, block=self._block_ms,
                                                        count=100) or []:
            for entry_id, fields in entries:
                self._last_id = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
                raw = fields.get(b"data") or fields.get("data")
                msg = json.loads(raw)
                if msg.get("origin") != self._origin:  # lo propio ya se entregó en publish
                    super().publish(msg["topic"], msg["payload"])

    async def run_reader(self) -> None:
        """Entrega a los handlers locales lo que publican otros procesos (desde que arranca el lector)."""
        while True:
            try:
                await self._read_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("lectura del bus Redis falló; reintento")
                await asyncio.sleep(1)

    def start_reader(self) -> None:
        if self._reader is None:
            self._reader = asyncio.create_task(self.run_reader())

    async def stop_reader(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
            self._reader = None


def make_bus(settings, *, origin: str | None = None) -> InProcessBus:
    """Bus según la configuración: Redis si hay procesos separados (worker arq), si no, en proceso."""
    backend = settings.bus
    if backend == "auto":
        backend = "redis" if settings.scheduler == "arq" else "inprocess"
    if backend == "inprocess":
        return InProcessBus()
    if backend != "redis":
        raise ValueError(f"DT_BUS={settings.bus!r} no válido: auto, inprocess o redis")
    import redis.asyncio as aioredis  # extra [redis]
    return RedisStreamsBus(aioredis.from_url(settings.redis_url), origin=origin)

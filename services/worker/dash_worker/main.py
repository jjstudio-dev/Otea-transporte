"""Worker arq: ejecuta las tareas que registran los plugins y las del core (copias, retención, disco).

Arranque: `arq dash_worker.main.WorkerSettings`. Los cron de arq son únicos por instante
(job id determinista), así que varias réplicas del worker no duplican ejecuciones.
"""

import logging

from arq import cron
from arq.connections import RedisSettings

from dash_core.bus import RedisStreamsBus, make_bus
from dash_core.cache import TTLCache
from dash_core.config import get_settings
from dash_core.coretasks import core_tasks
from dash_core.cron import parse_cron
from dash_core.plugins import PluginRegistry, TaskSpec
from dash_core.store import create_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("dash_worker")

settings = get_settings()
store = create_store(settings)
# Bus de Redis: lo que publica el worker (ingest.finished, events.*) llega a la API y a /stream
bus = make_bus(settings, origin="worker")
registry = PluginRegistry(settings, store=store, bus=bus, cache=TTLCache()).discover()


def _wrap(task: TaskSpec):
    async def run(ctx: dict, *args, **kwargs):
        return await task.fn(*args, **kwargs)

    run.__name__ = task.name.replace(".", "__").replace("-", "_")
    run.__qualname__ = run.__name__
    return run


_functions = []
_cron_jobs = []
for task in [*(t for p in registry.active() for t in p.ctx.tasks), *core_tasks(settings, store, bus, registry)]:
    fn = _wrap(task)
    _functions.append(fn)
    if task.schedule:
        try:
            _cron_jobs.append(cron(fn, name=task.name, **parse_cron(task.schedule)))
        except ValueError as exc:
            log.error("cron inválido en %s (%s): %s", task.name, task.schedule, exc)


async def startup(ctx: dict) -> None:
    await registry.startup()
    if isinstance(bus, RedisStreamsBus):  # p. ej. location.created desde la API
        bus.start_reader()
    log.info("worker listo: %d tareas, %d programadas", len(_functions), len(_cron_jobs))


async def shutdown(ctx: dict) -> None:
    if isinstance(bus, RedisStreamsBus):
        await bus.stop_reader()
    await bus.drain()
    await registry.shutdown()


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    functions = _functions
    cron_jobs = _cron_jobs
    on_startup = startup
    on_shutdown = shutdown

"""Planificador en proceso (modo dev / off-grid ligero). En Docker lo sustituye el worker arq."""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime

from .cron import parse_cron
from .plugins.base import TaskSpec
from .timeutil import utcnow

log = logging.getLogger("dash_core.scheduler")

_ATTR = {"minute": "minute", "hour": "hour", "day": "day", "month": "month"}


def cron_matches(fields: dict[str, set[int]], dt: datetime) -> bool:
    for name, allowed in fields.items():
        value = dt.weekday() if name == "weekday" else getattr(dt, _ATTR[name])
        if value not in allowed:
            return False
    return True


class InProcessScheduler:
    def __init__(self, tasks: list[TaskSpec], *, skip: Callable[[TaskSpec], str | None] | None = None):
        """skip(tarea) devuelve un motivo para no ejecutarla ahora (p. ej. 'offline') o None."""
        self.tasks = {t.name: t for t in tasks}
        self._skip = skip
        self._crons: dict[str, dict[str, set[int]]] = {}
        for t in tasks:
            if t.schedule:
                try:
                    self._crons[t.name] = parse_cron(t.schedule)
                except ValueError as exc:
                    log.error("cron inválido en %s: %s", t.name, exc)
        self._running: dict[str, asyncio.Task] = {}
        self._loop_task: asyncio.Task | None = None
        self.last_runs: dict[str, dict] = {}

    def start(self) -> None:
        for t in self.tasks.values():
            if t.run_on_start:
                self.trigger(t.name)
        self._loop_task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._loop_task:
            self._loop_task.cancel()
        for task in list(self._running.values()):
            task.cancel()
        await asyncio.gather(*self._running.values(), return_exceptions=True)

    def trigger(self, name: str) -> bool:
        """Lanza una tarea ya (si no está en marcha). Devuelve False si ya corría."""
        if name not in self.tasks:
            raise KeyError(name)
        current = self._running.get(name)
        if current and not current.done():
            return False
        self._running[name] = asyncio.create_task(self._run(self.tasks[name]))
        return True

    async def _run(self, task: TaskSpec) -> None:
        started = utcnow()
        reason = self._skip(task) if self._skip else None
        if reason:
            log.info("tarea %s saltada: %s", task.name, reason)
            self.last_runs[task.name] = {"at": started.isoformat(), "ok": True, "skipped": reason}
            return
        try:
            await task.fn()
            self.last_runs[task.name] = {"at": started.isoformat(), "ok": True}
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - una tarea rota no tumba el planificador
            log.exception("tarea %s falló", task.name)
            self.last_runs[task.name] = {"at": started.isoformat(), "ok": False, "error": str(exc)[:300]}

    async def _loop(self) -> None:
        while True:
            now = utcnow()
            await asyncio.sleep(60 - now.second - now.microsecond / 1e6 + 0.05)
            tick = utcnow().replace(second=0, microsecond=0)
            for name, fields in self._crons.items():
                if cron_matches(fields, tick):
                    self.trigger(name)

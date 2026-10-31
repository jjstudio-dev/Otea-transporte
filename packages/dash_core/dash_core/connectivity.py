"""Estado de la conexión a Internet.

Sondas ligeras (una petición pequeña a 2–3 hosts) cada `interval_s`:
- `online`: responden todas;
- `degraded`: responde alguna, o tardan más de `slow_s`;
- `offline`: no responde ninguna.

El estado viaja en `meta.connectivity` de cada respuesta, se publica en el bus como `connectivity.changed`
y el planificador salta las tareas de los plugins `network: internet` mientras está offline.
Sin sondas configuradas (tests, modo replay) el estado es siempre `online`.
"""

import asyncio
import logging
import time
from collections.abc import Callable

import httpx

from .timeutil import iso, utcnow

log = logging.getLogger("dash_core.connectivity")
STATES = ("online", "degraded", "offline")


class ConnectivityMonitor:
    def __init__(self, probes: list[str], *, interval_s: float = 60, timeout_s: float = 5, slow_s: float = 3,
                 user_agent: str = "Otea", transport: httpx.AsyncBaseTransport | None = None,
                 on_change: Callable[[str, str], None] | None = None):
        self.probes = list(probes)
        self.interval_s = interval_s
        self.slow_s = slow_s
        self.state = "online"
        self.checked_at: str | None = None
        self.details: dict[str, dict] = {}
        self._on_change = on_change
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s), follow_redirects=False,
                                         headers={"User-Agent": user_agent}, transport=transport)
        self._task: asyncio.Task | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.probes)

    async def _probe(self, url: str) -> dict:
        started = time.monotonic()
        try:
            resp = await self._client.get(url)
            ok = resp.status_code < 500
            return {"ok": ok, "status": resp.status_code, "ms": int((time.monotonic() - started) * 1000)}
        except httpx.HTTPError as exc:
            return {"ok": False, "error": type(exc).__name__, "ms": int((time.monotonic() - started) * 1000)}

    async def check(self) -> str:
        if not self.enabled:
            return self.state
        results = await asyncio.gather(*(self._probe(u) for u in self.probes))
        self.details = dict(zip(self.probes, results, strict=True))
        ok = [r for r in results if r["ok"]]
        if not ok:
            state = "offline"
        elif len(ok) < len(results) or any(r["ms"] > self.slow_s * 1000 for r in ok):
            state = "degraded"
        else:
            state = "online"
        self.checked_at = iso(utcnow())
        if state != self.state:
            previous, self.state = self.state, state
            log.warning("conectividad: %s -> %s", previous, state)
            if self._on_change:
                self._on_change(previous, state)
        return state

    def snapshot(self) -> dict:
        return {"state": self.state, "checked_at": self.checked_at, "probes": self.details,
                "enabled": self.enabled}

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - el monitor nunca debe caerse
                log.exception("fallo comprobando la conectividad")
            await asyncio.sleep(self.interval_s)

    def start(self) -> None:
        if self.enabled and self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        await self._client.aclose()

import asyncio
import os
import time
from collections import deque

_replay = False


def set_replay(on: bool) -> None:
    """El registro lo activa al instalar el transporte de replay (DT_HTTP_REPLAY, también desde .env)."""
    global _replay
    _replay = on


class WeightedRateLimiter:
    """Ventana deslizante de peso (presupuesto de llamadas).

    Algunas APIs cuentan una petición grande como varias (Open-Meteo: >2 semanas o >10 variables).
    acquire(peso) espera lo necesario para no superar `limit` en `window_s`.

    Prioridad: las llamadas normales hacen cola (FIFO) y solo usan `limit * (1 - reserve)`;
    las de `priority=True` (lo interactivo: geocodificar, tiempo actual bajo demanda) no esperan a esa
    cola y pueden usar el límite completo. Con `max_wait`, si no hay hueco a tiempo lanza TimeoutError.
    En modo replay no hay cuota real que proteger: no espera nunca.
    """

    def __init__(self, limit: float, window_s: float = 60.0, *, reserve: float = 0.0,
                 clock=time.monotonic, sleep=asyncio.sleep):
        self.limit = limit
        self.window_s = window_s
        self.reserve = reserve
        self._clock = clock
        self._sleep = sleep
        self._events: deque[tuple[float, float]] = deque()
        self._lock = asyncio.Lock()

    def used(self) -> float:
        self._prune(self._clock())
        return sum(w for _, w in self._events)

    def _prune(self, now: float) -> None:
        while self._events and self._events[0][0] <= now - self.window_s:
            self._events.popleft()

    async def acquire(self, weight: float = 1.0, *, priority: bool = False, max_wait: float | None = None) -> None:
        if _replay or os.environ.get("DT_HTTP_REPLAY"):
            return
        cap = self.limit if priority else self.limit * (1 - self.reserve)
        deadline = None if max_wait is None else self._clock() + max_wait
        if priority:
            return await self._wait_for_room(weight, cap, deadline)
        async with self._lock:
            await self._wait_for_room(weight, cap, deadline)

    async def _wait_for_room(self, weight: float, cap: float, deadline: float | None) -> None:
        while True:
            now = self._clock()
            self._prune(now)
            if not self._events or self.used() + weight <= cap:
                self._events.append((now, weight))
                return
            # Espera a que caduque lo más antiguo; si no hay bastante, el bucle vuelve a esperar
            wait = self._events[0][0] + self.window_s - now + 0.05
            if deadline is not None and now + wait > deadline:
                raise TimeoutError(f"sin cuota en {self.window_s:.0f} s (usado {self.used():.0f}/{cap:.0f})")
            await self._sleep(wait)

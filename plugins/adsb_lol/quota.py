"""Cupo de api.adsb.lol según sus propias cabeceras (normalización pura, sin E/S).

Verificado el 21-10-2026: `x-ratelimit-limit: 500, 4;w=1, 60;w=60, 500;w=86400` (500 peticiones al día por IP,
60 por minuto y 4 por segundo), `x-ratelimit-remaining` y `x-ratelimit-reset` (segundos hasta que se repone la
ventana más restrictiva). Los límites cambian con la carga, así que se leen en cada respuesta.
"""

import math
import re

MIN_INTERVAL_S = 60
MAX_BLOCK_S = 86400
_WINDOW = re.compile(r"(\d+);w=(\d+)")


def daily_limit(header: str | None) -> int | None:
    """La ventana más larga declarada (p. ej. 500 de `500;w=86400`)."""
    windows = [(int(w), int(n)) for n, w in _WINDOW.findall(header or "")]
    return max(windows)[1] if windows else None


def _int(value: str | None) -> int | None:
    try:
        return int(float(value)) if value not in (None, "") else None
    except ValueError:
        return None


def next_interval(headers, calls_per_poll: int) -> int:
    """Segundos hasta el siguiente sondeo para que el cupo restante llegue al final de su ventana."""
    remaining, reset = _int(headers.get("x-ratelimit-remaining")), _int(headers.get("x-ratelimit-reset"))
    if remaining is None or reset is None:
        return MIN_INTERVAL_S
    polls_left = remaining // max(1, calls_per_poll)
    if polls_left <= 0:
        return min(MAX_BLOCK_S, max(MIN_INTERVAL_S, reset))
    return max(MIN_INTERVAL_S, math.ceil(reset / polls_left * 1.05))


def blocked_for(headers) -> int:
    """Tras un 429: segundos hasta que se repone el cupo (como mínimo, el intervalo base)."""
    reset = _int(headers.get("x-ratelimit-reset")) or _int(headers.get("retry-after")) or 3600
    return min(MAX_BLOCK_S, max(MIN_INTERVAL_S, reset))

import time
from typing import Any


class TTLCache:
    """Caché en memoria con caducidad (modo dev). En producción el mismo papel lo hace Redis."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[float, Any]] = {}

    def set(self, key: str, value: Any, ttl_s: float) -> None:
        self._data[key] = (time.monotonic() + ttl_s, value)

    def get(self, key: str, default: Any = None) -> Any:
        item = self._data.get(key)
        if item is None:
            return default
        expires, value = item
        if expires < time.monotonic():
            self._data.pop(key, None)
            return default
        return value

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

"""Paginación por cursor.

El cursor es opaco para el cliente: JSON compacto en base64url, versionado. El servidor lo decodifica y
valida; uno manipulado o de otra versión responde 400 INVALID_PARAMETER.
"""

import base64
import json
from typing import Any

from .errors import ApiError

CURSOR_VERSION = 1


def encode_cursor(state: dict[str, Any]) -> str:
    raw = json.dumps({"v": CURSOR_VERSION, **state}, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    return base64.urlsafe_b64encode(raw.encode("utf-8")).rstrip(b"=").decode("ascii")


def decode_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        state = json.loads(raw)
    except (ValueError, json.JSONDecodeError):
        raise ApiError(400, "INVALID_PARAMETER", "cursor inválido") from None
    if not isinstance(state, dict) or state.pop("v", None) != CURSOR_VERSION:
        raise ApiError(400, "INVALID_PARAMETER", "cursor de otra versión: vuelve a empezar sin cursor")
    return state

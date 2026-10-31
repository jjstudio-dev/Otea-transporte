from typing import Any


class ApiError(Exception):
    """Error con el esquema estable de la API: {error: {code, message, details, trace_id}}."""

    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None, *,
                 headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}
        self.headers = headers or {}  # p. ej. Retry-After en RATE_LIMITED


class SourceUnavailable(ApiError):
    def __init__(self, source: str, reason: str):
        super().__init__(503, "SOURCE_UNAVAILABLE", f"La fuente {source} no responde",
                         {"source": source, "reason": reason})


class HostNotAllowed(Exception):
    """Un plugin intentó llamar a un host fuera de sus permissions.allowed_hosts."""


class ResponseTooLarge(Exception):
    pass

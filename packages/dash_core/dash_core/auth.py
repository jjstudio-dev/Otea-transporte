"""Piezas de seguridad del core. Sin E/S: el almacén y la API las usan.

- API keys: token aleatorio de 32 bytes con prefijo `dt_`. Solo se guarda su hash SHA-256.
- Scopes: `read:<área>`, `read:*`, `stream`, `export`, `ingest:<schema>`, `ingest:*` y `admin` (todo).
- Dueño único de la web: contraseña con argon2id y cookie de sesión firmada con HMAC-SHA256.
- Rate limit por key: cubo de fichas en memoria (con Redis cuando exista el perfil timescale).
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import time
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

TOKEN_PREFIX = "dt_"
READ_AREAS = ("weather", "history", "events", "alerts", "tracks", "layers", "status", "plugins")
# client:shared marca la key de un cliente compartido: se le aplica el filtro de licencias
SCOPES = frozenset({*(f"read:{a}" for a in READ_AREAS), "read:*", "stream", "export", "ingest:*", "admin",
                    "client:shared"})
_INGEST_RE = re.compile(r"^ingest:[a-z][a-z0-9_]{0,40}$")
LOOPBACK_NAMES = {"localhost", "ip6-localhost"}

_hasher = PasswordHasher()  # argon2id con los parámetros recomendados por argon2-cffi


# ------------------------------------------------------------------ scopes
def valid_scope(scope: str) -> bool:
    return scope in SCOPES or bool(_INGEST_RE.match(scope))


def grants(granted: set[str] | frozenset[str], required: str | None) -> bool:
    """¿Los scopes concedidos cubren el exigido? `admin` lo cubre todo; `read:*` cualquier `read:<x>`."""
    if required is None or "admin" in granted or required in granted:
        return True
    family = required.split(":", 1)[0]
    return ":" in required and f"{family}:*" in granted


# ------------------------------------------------------------------ API keys
def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ contraseña del dueño
def hash_password(password: str) -> str:
    if len(password) < 10:
        raise ValueError("La contraseña debe tener al menos 10 caracteres")
    return _hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


# ------------------------------------------------------------------ cookie de sesión
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_session(payload: dict, secret: bytes) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    mac = _b64(hmac.new(secret, body.encode(), hashlib.sha256).digest())
    return f"{body}.{mac}"


def verify_session(cookie: str, secret: bytes, *, now: float | None = None) -> dict | None:
    """Payload si la firma es válida y no ha caducado (`exp` en epoch); si no, None."""
    try:
        body, mac = cookie.split(".", 1)
        expected = _b64(hmac.new(secret, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(mac, expected):
            return None
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("exp", 0) < (now if now is not None else time.time()):
        return None
    return payload


# ------------------------------------------------------------------ red
def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    host = host.strip("[]").lower()
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_ip(host: str | None) -> bool:
    try:
        ipaddress.ip_address((host or "").strip("[]"))
        return True
    except ValueError:
        return False


# ------------------------------------------------------------------ rate limit
@dataclass
class _Bucket:
    tokens: float
    updated: float


class TokenBucketLimiter:
    """Cubo de fichas por clave: `rate_per_min` fichas por minuto, con ráfaga igual al ritmo."""

    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._buckets: dict[str, _Bucket] = {}

    def hit(self, key: str, rate_per_min: int) -> float:
        """Consume una ficha. Devuelve 0 si se permite; si no, los segundos que hay que esperar."""
        if rate_per_min <= 0:
            return 0.0
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = self._buckets[key] = _Bucket(tokens=float(rate_per_min), updated=now)
        per_s = rate_per_min / 60.0
        bucket.tokens = min(float(rate_per_min), bucket.tokens + (now - bucket.updated) * per_s)
        bucket.updated = now
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return 0.0
        return (1 - bucket.tokens) / per_s

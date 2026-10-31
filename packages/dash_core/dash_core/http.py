import asyncio
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from .errors import HostNotAllowed, ResponseTooLarge

DEFAULT_MAX_BYTES = 20 * 1024 * 1024
MAX_REDIRECTS = 3
CONNECT_TIMEOUT_S = 8.0       # TCP + TLS; con 3 s, un pico de red tumbaba ingestas (GDACS, CelesTrak)
CONNECT_RETRY_DELAY_S = 1.0
IDEMPOTENT = {"GET", "HEAD", "OPTIONS"}


class SafeHttpClient:
    """Cliente HTTP saliente que cada plugin recibe en su CoreContext.

    - Solo permite los hosts declarados en permissions.allowed_hosts del plugin.
    - Solo HTTPS, salvo plugins con network lan/device (receptores locales) y los hosts que el plugin declara en
      permissions.plain_http_hosts (organismos públicos que solo sirven http).
    - Sigue redirecciones manualmente y solo hacia hosts permitidos.
    - Corta respuestas mayores que max_bytes.
    - Envía un User-Agent identificable.
    - Reintenta una vez las peticiones idempotentes que no llegan a conectar.
    """

    def __init__(
        self,
        allowed_hosts: list[str],
        user_agent: str,
        *,
        allow_plain_http: bool = False,
        plain_http_hosts: list[str] | tuple[str, ...] = (),
        max_bytes: int = DEFAULT_MAX_BYTES,
        timeout: httpx.Timeout | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.allowed_hosts = {h.lower() for h in allowed_hosts}
        self.allow_plain_http = allow_plain_http
        self.plain_http_hosts = {h.lower() for h in plain_http_hosts}
        self.max_bytes = max_bytes
        self._client = httpx.AsyncClient(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=timeout or httpx.Timeout(10.0, connect=CONNECT_TIMEOUT_S),
            follow_redirects=False,
            transport=transport,
        )

    def check_url(self, url: str) -> None:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        plain_ok = self.allow_plain_http or host in self.plain_http_hosts
        allowed_schemes = {"https", "http"} if plain_ok else {"https"}
        if parts.scheme not in allowed_schemes:
            raise HostNotAllowed(f"Esquema no permitido: {parts.scheme!r} en {url}")
        if host not in self.allowed_hosts:
            raise HostNotAllowed(f"Host no permitido para este plugin: {host!r}")

    async def get(self, url: str, *, params: dict[str, Any] | None = None,
                  headers: dict[str, str] | None = None) -> httpx.Response:
        return await self.request("GET", url, params=params, headers=headers)

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        for _ in range(MAX_REDIRECTS + 1):
            self.check_url(url)
            req = self._client.build_request(method, url, **kwargs)
            try:
                resp = await self._client.send(req, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                # No llegó a conectar: no se envió nada, así que repetir un GET es seguro
                if method.upper() not in IDEMPOTENT:
                    raise
                await asyncio.sleep(CONNECT_RETRY_DELAY_S)
                resp = await self._client.send(self._client.build_request(method, url, **kwargs), stream=True)
            try:
                if resp.is_redirect:
                    location = resp.headers.get("location")
                    if not location:
                        return await self._read(resp)
                    url = urljoin(str(resp.url), location)
                    kwargs.pop("params", None)  # ya van incluidos en la URL de destino
                    continue
                return await self._read(resp)
            finally:
                await resp.aclose()
        raise HostNotAllowed(f"Demasiadas redirecciones desde {url}")

    async def _read(self, resp: httpx.Response) -> httpx.Response:
        declared = resp.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > self.max_bytes:
            raise ResponseTooLarge(f"{declared} bytes > {self.max_bytes}")
        body = bytearray()
        async for chunk in resp.aiter_bytes():
            body.extend(chunk)
            if len(body) > self.max_bytes:
                raise ResponseTooLarge(f"> {self.max_bytes} bytes")
        # Respuesta ya leída y descomprimida: se reconstruye sin content-encoding
        headers = [(k, v) for k, v in resp.headers.items() if k.lower() not in ("content-encoding", "content-length")]
        return httpx.Response(resp.status_code, headers=headers, content=bytes(body), request=resp.request)

    async def aclose(self) -> None:
        await self._client.aclose()

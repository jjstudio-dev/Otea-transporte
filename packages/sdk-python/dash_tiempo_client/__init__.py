"""Cliente Python mínimo de Dash Tiempo. Solo depende de httpx (y de websockets para el stream).

    from dash_tiempo_client import DashTiempo
    dt = DashTiempo("http://100.64.0.5:8000", "dt_…")
    resumen = dt.summary(location_id)
    cambios, cursor = dt.sync(["events", "series"], cursor=guardado)
"""

from collections.abc import Iterator
from typing import Any

import httpx

__all__ = ["DashTiempo", "DashTiempoError"]
APP = "/v1/x/app-api"


class DashTiempoError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message, self.details = status, code, message, details or {}


class DashTiempo:
    def __init__(self, base_url: str, api_key: str, *, http: httpx.Client | None = None, timeout: float = 30):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._http = http or httpx.Client(base_url=self.base_url, timeout=timeout)
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "DashTiempo":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ base
    def get(self, path: str, **params: Any) -> dict:
        """GET a cualquier ruta de /v1; devuelve el envelope {data, meta}."""
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        resp = self._http.get(path, params=clean, headers=self._headers)
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code >= 400:
            err = body.get("error", {})
            raise DashTiempoError(resp.status_code, err.get("code", "HTTP"), err.get("message", resp.text[:200]),
                                  err.get("details"))
        return body

    # ------------------------------------------------------------------ app-api
    def catalog(self) -> dict:
        return self.get(f"{APP}/catalog")["data"]

    def summary(self, location_id: str, model: str | None = None) -> dict:
        return self.get(f"{APP}/summary", location_id=location_id, model=model)["data"]

    def history(self, location_id: str, variables: list[str], **query: Any) -> dict[str, list]:
        """Todo el historial pedido, juntando los bloques del cursor."""
        out: dict[str, list] = {v: [] for v in variables}
        for block in self.iter_history(location_id, variables, **query):
            for var, points in block.items():
                out[var].extend(points)
        return out

    def iter_history(self, location_id: str, variables: list[str], **query: Any) -> Iterator[dict[str, list]]:
        cursor = None
        while True:
            data = self.get(f"{APP}/history", location_id=location_id, variables=",".join(variables),
                            cursor=cursor, **query)["data"]
            yield data["series"]
            if not data["has_more"]:
                return
            cursor = data["cursor"]

    def sync(self, datasets: list[str], cursor: str | None = None, *, location_id: str | None = None,
             limit: int = 1000) -> tuple[dict[str, list], str]:
        """Cambios desde `cursor` (None = desde el principio). Guarda el cursor devuelto para la próxima vez."""
        changes: dict[str, list] = {d: [] for d in datasets}
        while True:
            data = self.get(f"{APP}/sync", datasets=",".join(datasets), cursor=cursor, location_id=location_id,
                            limit=limit)["data"]
            for d in datasets:
                changes[d].extend(data.get(d, []))
            cursor = data["cursor"]
            if not data["has_more"]:
                return changes, cursor

    def export(self, dataset: str, *, format: str = "csv", **query: Any) -> Iterator[bytes]:
        """Descarga en streaming (CSV, NDJSON o GeoJSON) sin cargarla entera en memoria."""
        params = {k: v for k, v in {"dataset": dataset, "format": format, **query}.items() if v is not None}
        with self._http.stream("GET", f"{APP}/export", params=params, headers=self._headers) as resp:
            if resp.status_code >= 400:
                resp.read()
                err = resp.json().get("error", {})
                raise DashTiempoError(resp.status_code, err.get("code", "HTTP"), err.get("message", ""))
            yield from resp.iter_bytes()

    async def stream(self, topics: list[str]):
        """Generador asíncrono de mensajes en vivo (requiere el extra `stream`: pip install websockets)."""
        import json

        import websockets
        url = self.base_url.replace("http", "ws", 1) + f"{APP}/stream?topics={','.join(topics)}"
        async with websockets.connect(url, additional_headers=self._headers) as ws:
            async for raw in ws:
                yield json.loads(raw)

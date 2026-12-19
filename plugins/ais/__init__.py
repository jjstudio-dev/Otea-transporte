"""Barcos en vivo (AIS) sobre las aguas de España con AISStream.

AISStream solo ofrece un WebSocket y exige una clave gratuita (`secrets/aisstream_api_key`). Cada minuto se abre
una ventana corta de escucha (la zona es fija: España y sus islas) y los mensajes se funden en un estado por MMSI
que alimenta `/v1/tracks?type=vessel` y las estelas. Sin clave el addon queda inactivo sin errores. El formato no se
ha podido verificar en vivo sin clave: la fixture es sintética y debe contrastarse con el primer mensaje real.
"""

import asyncio
import contextlib
import json
from datetime import timedelta

from dash_core.sdk import CoreContext, LicenseNotice, Plugin, SourceUnavailable, TrackPoint, iso, utcnow

from .normalize import merge, parse_message, to_item

SOURCE = "aisstream"
URL = "wss://stream.aisstream.io/v0/stream"
HOST = "stream.aisstream.io"
# Península, Baleares, Estrecho y Canarias: [[lat_sur, lon_oeste], [lat_norte, lon_este]]
BOXES = [[[27.0, -19.0], [44.5, 5.5]]]
WINDOW_S = 40
MAX_MESSAGES = 30000
KEEP_MIN = 30                 # un barco sin mensajes en 30 min sale del mapa
NOTICE = LicenseNotice(source=SOURCE, license="Términos de AISStream (uso no comercial, con atribución)",
                       text="Datos AIS: AISStream", url="https://aisstream.io/")


def default_connect(url: str):
    from websockets.asyncio.client import connect  # dependencia de uvicorn[standard]
    return connect(url, open_timeout=15, max_size=2**20)


class AisPlugin(Plugin):
    def register(self, ctx: CoreContext, connect=None) -> None:
        self.ctx = ctx
        self._connect = connect or default_connect
        self._vessels: dict[int, dict] = {}
        self._lock = asyncio.Lock()
        ctx.add_task("ventana", self.poll, "* * * * *", run_on_start=True)

    async def poll(self) -> None:
        key = self.ctx.secrets.get("aisstream_api_key")
        if not key:
            self.ctx.log.info("ais: falta el secreto aisstream_api_key; sin barcos (clave gratuita en aisstream.io)")
            return
        if HOST not in self.ctx.http.allowed_hosts:
            raise SourceUnavailable(SOURCE, f"{HOST} no está en allowed_hosts")
        if self._lock.locked():
            return
        async with self._lock, self.ctx.ingest(SOURCE, "positions") as run:
            touched = await self.listen(key)
            run.calls += 1
            now = utcnow()
            horizon = iso(now - timedelta(minutes=KEEP_MIN))
            self._vessels = {m: v for m, v in self._vessels.items() if (v.get("seen") or "") >= horizon}
            items = [i for v in self._vessels.values() if (i := to_item(v))]
            self.ctx.cache.set("tracks:vessel", {"updated_at": iso(now), "items": items, "sources": [SOURCE]},
                               WINDOW_S + 180)
            fresh = [self._vessels[m] for m in touched if m in self._vessels and "lat" in self._vessels[m]]
            labels = {("vessel", str(v["mmsi"])): {"label": v.get("name") or f"MMSI {v['mmsi']}", "source": SOURCE,
                      "properties": {k: v[k] for k in ("ship_type", "destination") if v.get(k)}} for v in fresh}
            points = [TrackPoint("vessel", str(v["mmsi"]), v.get("at") or iso(now), v["lat"], v["lon"], SOURCE,
                                 None, v.get("heading_deg"), v.get("speed_ms")) for v in fresh]
            run.add(await self.ctx.store.add_track_points(points, labels))

    async def listen(self, key: str) -> set[int]:
        """Una ventana de escucha: devuelve los MMSI que han dado posición."""
        touched: set[int] = set()
        seen = iso(utcnow())
        subscribe = {"APIKey": key, "BoundingBoxes": BOXES,
                     "FilterMessageTypes": ["PositionReport", "StandardClassBPositionReport", "ShipStaticData"]}
        count = 0
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(WINDOW_S):
                async with self._connect(URL) as ws:
                    await ws.send(json.dumps(subscribe))
                    async for raw in ws:
                        count += 1
                        try:
                            parsed = parse_message(json.loads(raw))
                        except ValueError:
                            continue
                        if parsed:
                            merge(self._vessels, parsed)
                            self._vessels[parsed["mmsi"]]["seen"] = seen
                            if parsed["kind"] == "position":
                                touched.add(parsed["mmsi"])
                        if count >= MAX_MESSAGES:
                            break
        return touched


def create_plugin() -> Plugin:
    return AisPlugin()

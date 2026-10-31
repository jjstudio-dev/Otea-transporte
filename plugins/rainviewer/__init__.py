"""RainViewer: mosaico mundial de radar de precipitación (capa por fotogramas).

`weather-maps.json` lista los fotogramas de las últimas 2 h, cada 10 min. Cada uno tiene una ruta con hash
(`/v2/radar/<hash>`); la API antigua por instante responde 410. Términos (verificados el 20-10-2026): uso
personal, atribución a RainViewer, zoom máximo 7 y solo el esquema de color 2 (Universal Blue). No hay
ingesta: el core pide la lista cuando la web la necesita y cachea las teselas.
"""

from dash_core.sdk import CoreContext, LayerFrame, LayerSpec, Plugin, from_epoch

INDEX_URL = "https://api.rainviewer.com/public/weather-maps.json"
HOST = "https://tilecache.rainviewer.com"
COLOR, OPTIONS = 2, "1_1"            # Universal Blue · suavizado y nieve aparte

LAYER = LayerSpec(
    id="rainviewer.radar", title="Radar de lluvia (RainViewer, mundial)", group="precip", kind="xyz",
    time="frames", max_zoom=7, ttl_s=86400, frames_ttl_s=300, opacity=0.75,
    attribution="RainViewer · el color es reflectividad (no mm/h) y un hueco sin eco no significa que no llueva",
)


def frames(payload: dict) -> list[LayerFrame]:
    """Normalización pura: índice de RainViewer -> fotogramas pasados y de nowcast, en orden temporal."""
    host = payload.get("host") or HOST
    if host != HOST:   # la plantilla sale de la respuesta: solo se acepta el host permitido
        raise ValueError(f"host inesperado en weather-maps.json: {host}")
    radar = payload.get("radar") or {}
    out = []
    for item in [*radar.get("past", []), *radar.get("nowcast", [])]:
        path = item["path"]
        out.append(LayerFrame(id=path.rsplit("/", 1)[-1], time=from_epoch(item["time"]),
                              url=f"{host}{path}/256/{{z}}/{{x}}/{{y}}/{COLOR}/{OPTIONS}.png"))
    return sorted(out, key=lambda f: f.time)


class RainviewerPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_layer(LAYER.model_copy(), frames=self.frames)

    async def frames(self) -> list[LayerFrame]:
        resp = await self.ctx.http.get(INDEX_URL)
        resp.raise_for_status()
        return frames(resp.json())


def create_plugin() -> Plugin:
    return RainviewerPlugin()

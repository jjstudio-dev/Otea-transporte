import json
from pathlib import Path

from dash_core.testing import make_ctx
from dt_plugins.ais import create_plugin
from dt_plugins.ais.normalize import merge, parse_message, ship_kind, to_item

PLUGIN_DIR = Path(__file__).parents[1]
MESSAGES = json.loads((PLUGIN_DIR / "fixtures" / "SINTETICA_aisstream_mensajes.json").read_text(encoding="utf-8"))


class FakeSocket:
    """Imita la conexión de `websockets`: recuerda lo enviado y entrega los mensajes uno a uno."""

    def __init__(self, messages):
        self.sent, self._messages = [], messages

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, data):
        self.sent.append(json.loads(data))

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for m in self._messages:
            yield json.dumps(m)


def test_position_in_si_units_and_course():
    a = parse_message(MESSAGES[0])
    assert a["kind"] == "position" and a["mmsi"] == 224123456 and a["name"] == "MAR DE LEVANTE"
    assert a["speed_ms"] == round(12.3 * 0.514444, 2) and a["heading_deg"] == 90
    assert a["at"] == "2026-11-01T17:50:12.318353Z" or a["at"].startswith("2026-11-01T17:50:12")
    b = parse_message(MESSAGES[2])                        # clase B: sin rumbo (511) ni rumbo sobre fondo (360)
    assert b["heading_deg"] is None and b["speed_ms"] == round(0.1 * 0.514444, 2)


def test_unavailable_position_and_unknown_types_are_dropped():
    assert parse_message(MESSAGES[3]) is None             # lat 91 / lon 181 = «sin posición»
    assert parse_message({"MessageType": "AidsToNavigationReport", "MetaData": {"MMSI": 1}}) is None
    assert parse_message("basura") is None and parse_message({"MessageType": "PositionReport"}) is None


def test_static_data_completes_the_vessel():
    vessels = {}
    for raw in MESSAGES[:3]:
        merge(vessels, parse_message(raw))
    item = to_item(vessels[224123456])
    assert item["ship_type"] == "carga" and item["destination"] == "BARCELONA" and item["military"] is False
    assert to_item({"mmsi": 5}) is None                   # solo datos estáticos: aún no hay posición
    assert ship_kind(35) == "militar" and ship_kind(0) is None and ship_kind(65) == "pasaje"


async def test_without_key_does_nothing(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx, connect=lambda url: (_ for _ in ()).throw(AssertionError("no debe conectar")))
    await plugin.poll()
    assert ctx.cache.get("tracks:vessel") is None
    await ctx.http.aclose()
    ctx.store.close()


async def test_window_feeds_tracks_cache_and_store(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    ctx.secrets.get = lambda name, *a: "clave-de-prueba" if name == "aisstream_api_key" else None
    socket = FakeSocket(MESSAGES)
    plugin = create_plugin()
    plugin.register(ctx, connect=lambda url: socket)
    await plugin.poll()
    assert socket.sent[0]["APIKey"] == "clave-de-prueba" and socket.sent[0]["BoundingBoxes"]
    live = ctx.cache.get("tracks:vessel")
    assert {i["id"] for i in live["items"]} == {"224123456", "225987654"} and live["sources"] == ["aisstream"]
    trail = await ctx.store.trail("vessel", "224123456", start="2026-11-01T00:00:00Z")
    assert len(trail) == 1
    await ctx.http.aclose()
    ctx.store.close()

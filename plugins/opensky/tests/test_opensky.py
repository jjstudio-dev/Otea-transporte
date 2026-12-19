import json
from pathlib import Path

import httpx
import pytest

from dash_core.sdk import SourceUnavailable
from dash_core.testing import make_ctx
from dt_plugins.opensky import create_plugin, next_interval_s
from dt_plugins.opensky.normalize import merge_boxes, normalize_states

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURE = PLUGIN_DIR / "fixtures" / "opensky_states_ES_2026-11-01_recorte.json"
PAYLOAD = json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_real_states_in_si_units():
    planes = normalize_states(PAYLOAD)
    assert 30 < len(planes) <= 40
    p = planes[0]
    assert p["id"] == "39de4b" and p["callsign"] == "TVF49QQ" and p["updated_at"] == "2026-11-01T17:58:29Z"
    assert p["alt_m"] == 12298.68 and p["speed_ms"] == 244.66 and p["on_ground"] is False   # altitud geométrica
    assert all(-90 <= x["lat"] <= 90 and -180 <= x["lon"] <= 180 for x in planes)


def test_states_without_position_or_malformed_are_dropped():
    assert normalize_states({"states": [["abc123", "X", "Spain", 1, 1, None, None], "basura", [], [5, 5]]}) == []
    assert normalize_states({"states": None}) == [] and normalize_states({}) == []
    short = normalize_states({"states": [["abc123", None, "Spain", 1793555894, None, -0.5, 39.5]]})
    assert short[0]["label"] == "ABC123" and short[0]["alt_m"] is None and short[0]["category"] is None


def test_merge_keeps_most_recent_position():
    a = {"id": "x", "updated_at": "2026-11-01T10:00:00Z", "lat": 1}
    b = {"id": "x", "updated_at": "2026-11-01T10:00:05Z", "lat": 2}
    assert merge_boxes([[a], [b]]) == [b] and len(merge_boxes([[a], [{**a, "id": "y"}]])) == 2


def test_interval_spreads_the_remaining_credits():
    assert next_interval_s(None) == 360
    assert next_interval_s(400) == 864 and next_interval_s(8) == 1800 and next_interval_s(20000) == 120
    assert next_interval_s(0) == 1800


async def test_replay_poll_fills_the_cache_and_waits(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    live = ctx.cache.get("opensky:aircraft")
    assert live and 30 < len(live["items"]) <= 40
    state = await ctx.store.kv_get("opensky:state")
    assert state["blocked"] is False and state["interval_s"] >= 120
    await plugin.poll()                                  # aún no toca: no hay una segunda ronda de peticiones
    assert (await ctx.store.kv_get("opensky:state")) == state
    await ctx.http.aclose()
    ctx.store.close()


async def test_quota_exhausted_blocks_until_retry_after(tmp_path):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429, headers={"x-rate-limit-retry-after-seconds": "7200"})
    ctx = make_ctx(PLUGIN_DIR, tmp_path, transport=httpx.MockTransport(handler))
    plugin = create_plugin()
    plugin.register(ctx)
    with pytest.raises(SourceUnavailable):
        await plugin.poll()
    state = await ctx.store.kv_get("opensky:state")
    assert state["blocked"] is True and state["resume_at"].endswith("Z")
    await plugin.poll()
    assert len(calls) == 1                               # bloqueado: no vuelve a preguntar
    await ctx.http.aclose()
    ctx.store.close()

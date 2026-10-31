import pytest

from conftest import fixture_json
from dt_plugins.adsb_lol.normalize import normalize_aircraft, track_points


def test_normalize_real_point_fixture():
    items = normalize_aircraft(fixture_json("adsb_lol/fixtures/point_madrid.json"))
    assert len(items) >= 20
    ryr = next(i for i in items if i["id"] == "4ca9c1")
    assert ryr["callsign"] == "RYR8NL" and ryr["registration"] == "EI-EVA" and ryr["type"] == "B738"
    assert ryr["alt_m"] == round(36000 * 0.3048, 1) and ryr["speed_ms"] == round(434.1 * 0.514444, 1)
    assert ryr["military"] is False and ryr["gnss_degraded"] is False
    pts = track_points(items, "2026-10-19T21:00:00Z")
    assert pts[0].object_type == "aircraft" and pts[0].at == "2026-10-19T21:00:00Z"


def test_military_flag_from_dbflags():
    items = normalize_aircraft(fixture_json("adsb_lol/fixtures/mil_sample.json"))
    assert items and all(i["military"] for i in items)


# ------------------------------------------------------------------ cupo de api.adsb.lol
REAL_429 = {"x-ratelimit-limit": "500, 4;w=1, 60;w=60, 500;w=86400", "x-ratelimit-remaining": "0",
            "x-ratelimit-reset": "60973"}                                  # cabeceras reales del 21-10-2026


def test_quota_interval_from_real_headers():
    from dt_plugins.adsb_lol.quota import blocked_for, daily_limit, next_interval
    assert daily_limit(REAL_429["x-ratelimit-limit"]) == 500
    # 400 peticiones en 20 h y 4 por sondeo: 100 sondeos -> uno cada ~12,6 min
    assert next_interval({"x-ratelimit-remaining": "400", "x-ratelimit-reset": "72000"}, 4) == 756
    assert next_interval({"x-ratelimit-remaining": "60", "x-ratelimit-reset": "30"}, 4) == 60     # mínimo 1 min
    assert next_interval({}, 4) == 60                                                            # sin cabeceras
    assert next_interval({"x-ratelimit-remaining": "3", "x-ratelimit-reset": "500"}, 4) == 500   # no da para otro
    assert blocked_for(REAL_429) == 60973


async def test_poll_stops_after_429_and_resumes(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    import httpx

    from dash_core.testing import make_ctx
    from dt_plugins import adsb_lol

    t0 = datetime(2026, 10, 21, 7, 0, tzinfo=UTC)
    clock = {"now": t0}
    monkeypatch.setattr(adsb_lol, "utcnow", lambda: clock["now"])
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(429, headers=REAL_429)

    plugin_dir = Path(adsb_lol.__file__).parent
    ctx = make_ctx(plugin_dir, tmp_path, transport=httpx.MockTransport(handler))
    plugin = adsb_lol.create_plugin()
    plugin.register(ctx)
    with pytest.raises(RuntimeError, match="cupo agotado .500"):
        await plugin.poll()
    assert len(calls) == 1                                       # se para en la primera respuesta 429
    clock["now"] = t0 + timedelta(hours=1)
    await plugin.poll()                                          # bloqueado: ni petición ni ejecución nueva
    assert len(calls) == 1 and len(await ctx.store.recent_runs(limit=5)) == 1
    again = adsb_lol.create_plugin()                             # reinicio: el bloqueo sigue (kv)
    again.register(ctx)
    await again.poll()
    assert len(calls) == 1
    assert (await ctx.store.kv_get("adsb-lol:quota"))["resume_at"] == "2026-10-21T23:56:13Z"
    clock["now"] = t0 + timedelta(seconds=60974)
    with pytest.raises(RuntimeError):
        await again.poll()                                       # pasado el reset vuelve a preguntar
    assert len(calls) == 2
    await ctx.http.aclose()
    ctx.store.close()

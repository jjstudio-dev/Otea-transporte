from pathlib import Path

from dash_core.testing import load_fixture, make_ctx
from dt_plugins.firms import FEEDS, create_plugin
from dt_plugins.firms.normalize import normalize_active_fires

PLUGIN_DIR = Path(__file__).parents[1]
HEADER = ("latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,confidence,version,bright_ti5,frp,"
          "daynight\n")


def test_normalize_real_europe_file():
    events, read = normalize_active_fires(load_fixture(PLUGIN_DIR, "J1_VIIRS_C2_Europe_24h.csv"))
    assert read == 817 and len(events) == 48                    # solo Península, Baleares y Canarias
    e = events[0]
    assert (e.type, e.started_at, e.magnitude_unit) == ("fire", "2026-10-19T02:00:00Z", "MW (FRP)")
    assert e.properties["satellite"] == "NOAA-20" and e.properties["confidence"] in {"low", "nominal", "high"}
    assert all(-18.5 <= x.lon <= 5 and 27.3 <= x.lat <= 44.5 for x in events)
    assert len({x.external_id for x in events}) == len(events)


def test_canarias_and_bad_rows():
    text = HEADER + ("28.3,-16.5,330,0.4,0.4,2026-10-20,0105,N21,high,2.0NRT,290,12.5,N\n"
                     "48.8,2.3,330,0.4,0.4,2026-10-20,0105,N21,high,2.0NRT,290,1.0,N\n"
                     "x,y,,,,2026-10-20,0105,N21,high,2.0NRT,,,N\n")
    events, read = normalize_active_fires(text)
    assert read == 3 and [round(e.lat, 1) for e in events] == [28.3]
    assert events[0].started_at == "2026-10-20T01:05:00Z" and events[0].title.endswith("(12.5 MW)")


def test_no_snpp_feeds():
    """S-NPP NRT deja de distribuirse el 01-11-2026: solo NOAA-20 y NOAA-21."""
    assert all(("noaa-20" in path or "noaa-21" in path) for path, _ in FEEDS.values())


async def test_tasks_ingest_idempotently_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    tasks = {t.name: t for t in ctx.tasks}
    await tasks["firms.noaa20_europe"].fn()
    await tasks["firms.noaa20_europe"].fn()                     # misma descarga: sin duplicados
    await tasks["firms.noaa21_europe"].fn()
    await tasks["firms.noaa20_africa"].fn()
    fires = await ctx.store.query_events(types=["fire"], sources=["firms"], limit=10_000)
    assert len(fires) == 48 + 53
    runs = {r["product"]: r for r in await ctx.store.source_summary()}
    assert runs["noaa20_europe"]["runs"] == 2 and runs["noaa20_europe"]["last_status"] == "success"
    await ctx.http.aclose()
    ctx.store.close()


import pytest  # noqa: E402


@pytest.mark.live
async def test_live_feed_shape():
    import httpx

    from dt_plugins.firms import BASE
    async with httpx.AsyncClient(timeout=60) as http:
        r = await http.get(f"{BASE}/{FEEDS['noaa21_europe'][0]}")
    assert r.status_code == 200 and r.text.startswith("latitude,longitude,bright_ti4")
    events, read = normalize_active_fires(r.text)
    assert read > 0 and all(e.started_at.endswith("Z") for e in events)

from pathlib import Path

from dash_core.testing import load_fixture, make_ctx
from dt_plugins.cems_rapid import create_plugin, normalize

PLUGIN_DIR = Path(__file__).parents[1]


def test_normalize_real_activations():
    events, read = normalize(load_fixture(PLUGIN_DIR, "public_activations_info_2026-10-20.json"))
    assert read == len(events) == 50
    valencia = events[0]
    assert valencia.external_id == "EMSR935" and valencia.type == "flood"
    assert valencia.started_at == "2026-10-19T03:10:00Z" and valencia.ended_at is None
    assert round(valencia.lat, 2) == 38.82 and round(valencia.lon, 2) == 0.02
    assert valencia.properties["countries"] == ["Spain"] and valencia.properties["closed"] is False
    assert valencia.url == "https://rapidmapping.emergency.copernicus.eu/EMSR935"
    closed = next(e for e in events if e.properties["closed"])
    assert closed.ended_at is not None
    assert {e.type for e in events} <= {"flood", "fire", "earthquake", "storm", "volcano", "landslide", "tsunami",
                                        "disaster"}


def test_bad_items_are_skipped():
    events, read = normalize({"results": [{"code": "X"}, {"code": "Y", "eventTime": "2026-10-01T00:00:00",
                                                          "centroid": None, "category": "Other"}]})
    assert read == 2 and [(e.external_id, e.type, e.lat) for e in events] == [("Y", "disaster", None)]


async def test_poll_ingests_idempotently_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    await plugin.poll()
    runs = await ctx.store.recent_runs(source="cems-rapid")
    assert [r["accepted_count"] for r in runs] == [0, 50]
    assert len(await ctx.store.query_events(sources=["cems-rapid"])) == 50
    await ctx.http.aclose()
    ctx.store.close()

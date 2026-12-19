from pathlib import Path

from dash_core.testing import make_ctx
from dt_plugins.volcanes import create_plugin
from dt_plugins.volcanes.normalize import parse_report, to_event

PLUGIN_DIR = Path(__file__).parents[1]
REPORT = (PLUGIN_DIR / "fixtures" / "gvp_weekly_2026-11-01.xml").read_bytes()


def test_real_report_parses_every_volcano():
    volcanoes = parse_report(REPORT)
    assert len(volcanoes) == 27
    krakatau = next(v for v in volcanoes if v["name"] == "Krakatau")
    assert krakatau["country"] == "Indonesia" and krakatau["activity"] == "new" and krakatau["vn"] == "262000"
    assert (krakatau["lat"], krakatau["lon"]) == (-6.1009, 105.4233) and krakatau["published_at"].endswith("Z")
    assert krakatau["period"] == "8 October-14 October 2026" and "<" not in krakatau["summary"]
    assert "Alert Level was raised to 3" in krakatau["summary"]


def test_event_per_volcano_and_week():
    event = to_event(parse_report(REPORT)[0])
    assert event.type == "volcano" and event.external_id.startswith("262000-2026-10-")
    assert event.properties["gvp_number"] == "262000" and event.title.startswith("Krakatau (Indonesia)")


def test_bad_items_are_dropped():
    xml = (b"<rss xmlns:georss='http://www.georss.org/georss'><channel>"
           b"<item><title>sin formato</title></item>"
           b"<item><title>A (B) - Report for 1 May-7 May 2026 - New Unrest</title><guid>x#vn_1</guid></item>"
           b"</channel></rss>")
    assert parse_report(xml) == []


async def test_replay_stores_events(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    events = await ctx.store.query_events(types=["volcano"], limit=100)
    assert len(events) == 27 and {e["source"] for e in events} == {"volcanes"}
    await ctx.http.aclose()
    ctx.store.close()

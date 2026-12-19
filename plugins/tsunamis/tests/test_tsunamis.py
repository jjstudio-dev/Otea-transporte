from pathlib import Path

from dash_core.testing import make_ctx
from dt_plugins.tsunamis import create_plugin
from dt_plugins.tsunamis.normalize import is_threat, parse_feed, to_event

PLUGIN_DIR = Path(__file__).parents[1]
FIXTURES = PLUGIN_DIR / "fixtures"
PAAQ = (FIXTURES / "tsunami_gov_PAAQ_2026-11-01.xml").read_text(encoding="utf-8")
PHEB = (FIXTURES / "tsunami_gov_PHEB_2026-11-01.xml").read_text(encoding="utf-8")


def test_real_bulletins_are_informational():
    [b] = parse_feed(PAAQ, "NTWC")
    assert b["region"] == "45 miles NE of Homer, Alaska" and b["category"] == "Information"
    assert b["magnitude"] == 4.2 and b["magnitude_unit"] == "Ml" and (b["lat"], b["lon"]) == (60.222, -150.941)
    assert b["issued_at"] == "2026-11-01T11:32:59Z" and b["cap_url"].endswith("PAAQCAP.xml")
    assert "NO tsunami danger" in b["note"]
    [h] = parse_feed(PHEB, "PTWC")
    assert h["magnitude"] == 7.0 and h["magnitude_unit"] == "Mwp"
    assert not is_threat(b) and to_event(b) is None and to_event(h) is None


def test_warning_becomes_a_tsunami_event():
    warning = PHEB.replace("<strong>Category:</strong> Information", "<strong>Category:</strong> Warning")
    [b] = parse_feed(warning, "PTWC")
    event = to_event(b)
    assert b["category"] == "Warning" and event.type == "tsunami" and event.magnitude == 7.0
    assert event.title.startswith("Tsunami: aviso") and event.source == "tsunamis"


def test_entry_without_time_is_dropped():
    assert parse_feed(PAAQ.replace("<updated>2026-11-01T11:32:59Z</updated>\n<geo:lat>", "<geo:lat>"), "X") == []


async def test_replay_keeps_state_of_both_centers(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    data = (await ctx.store.get_snapshot("tsunamis", "boletines"))["data"]
    assert len(data["items"]) == 2 and not any(i["threat"] for i in data["items"])
    await ctx.http.aclose()
    ctx.store.close()

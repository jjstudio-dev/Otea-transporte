from pathlib import Path

from dash_core.sdk import parse_iso
from dash_core.testing import make_ctx
from dt_plugins.ndbc import create_plugin, normalize, with_age

PLUGIN_DIR = Path(__file__).parents[1]
TEXT = (PLUGIN_DIR / "fixtures" / "latest_obs_2026-10-29.txt").read_text(encoding="utf-8")
NOW = parse_iso("2026-10-29T18:40:00Z")
ROW = "41065 32.8 -79.6 2026 10 29 17 55 MM MM MM 1.2 9 5.1 111 MM MM MM MM MM MM MM"


def test_normalize_real_capture_keeps_only_buoys_with_waves():
    buoys = normalize(TEXT)
    assert len(buoys) == 22                                   # las 3 filas sin WVHT quedan fuera
    assert all(b["observed_at"].endswith("Z") and b["wave_height"] >= 0 for b in buoys)
    with_dir = [b for b in buoys if b["wave_direction"] is not None]
    assert with_dir and all(0 <= b["wave_direction"] <= 360 for b in with_dir)
    assert any(b["wave_direction"] is None for b in buoys)    # MM -> null, nunca 0


def test_missing_marker_is_null_and_bad_rows_are_dropped():
    assert normalize(ROW)[0]["wind_speed"] is None
    assert normalize(ROW.replace("32.8", "99.0")) == []
    assert normalize("solo tres columnas") == []


def test_age_marks_stale_and_expired():
    buoys = normalize(TEXT)
    rows = with_age(buoys, NOW)
    assert rows and {r["status"] for r in rows} <= {"fresh", "stale"}
    assert with_age(buoys, parse_iso("2026-10-30T18:40:00Z")) == []


async def test_poll_stores_buoys_from_replay(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    await plugin.poll()
    saved = await ctx.store.kv_get("ndbc:boyas")
    assert len(saved["buoys"]) == 22 and saved["fetched_at"].endswith("Z")
    await ctx.http.aclose()
    ctx.store.close()

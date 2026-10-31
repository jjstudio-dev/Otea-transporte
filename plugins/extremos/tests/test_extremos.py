from datetime import date, timedelta
from pathlib import Path

import pytest

from dash_core.sdk import Forecast, Observation, iso, parse_iso
from dash_core.testing import make_ctx
from dt_plugins.extremos import create_plugin
from dt_plugins.extremos.normalize import climatology, episodes, percentile, title

PLUGIN_DIR = Path(__file__).parents[1]
NOW = parse_iso("2026-07-10T09:00:00Z")


def test_percentile_matches_numpy_linear():
    vals = list(range(1, 101))
    assert percentile(vals, 95) == 95.05 and percentile(vals, 5) == 5.95 and percentile([], 50) is None


def test_climatology_uses_normal_period_and_window():
    # Máximas sintéticas: 30 °C todos los días de 1991-2020, salvo 45 °C fuera de la normal (2021)
    series = [[f"{y}-07-{d:02d}", 30.0] for y in range(1991, 2021) for d in range(1, 32)]
    series += [["2021-07-10", 45.0]]
    c = climatology(series, [date(2026, 7, 10)])["2026-07-10"]
    assert c["p95"] == 30.0 and c["p5"] == 30.0
    assert climatology(series[:50], [date(2026, 7, 10)])["2026-07-10"] == {}     # pocos datos: sin percentiles


def _day(i, mx, mn, p95=35, p99=39, p5=10, p10=12):
    return {"date": f"2026-07-{10 + i:02d}", "max": mx, "min": mn, "p95_max": p95, "p99_max": p99, "p5_min": p5,
            "p10_min": p10}


def test_episodes_rules():
    eps = episodes([_day(0, 36, 22), _day(1, 37, 23), _day(2, 38, 24), _day(3, 30, 18), _day(4, 41, 26)])
    kinds = {(e["kind"], e["level"], e["days"]) for e in eps}
    assert ("heat", "orange", 3) in kinds                          # 3 días ≥ p95
    assert ("heat", "red", 1) in kinds                             # ≥ p99 y ≥ 40 °C
    assert ("tropical_nights", "yellow", 3) in kinds and ("torrid_nights", "yellow", 1) in kinds
    cold = episodes([_day(0, 15, 9), _day(1, 14, 8), _day(2, 16, 9.5), _day(3, 20, 13)])
    assert [(e["kind"], e["level"]) for e in cold] == [("cold", "orange")]
    assert [e["kind"] for e in episodes([_day(0, 15, -1, p5=-4, p10=2)])] == ["frost"]
    assert episodes([_day(0, 15, -1, p5=-8, p10=-3)]) == []        # helar es lo normal ahí
    assert title({"kind": "heat", "days": 3, "peak": 38.4}) == (
        "Previsión de episodio de calor (como una ola de calor local): máxima de 38 °C")
    assert title({"kind": "cold", "days": 1, "peak": 5.4}) == "Previsión de frío anómalo: mínima de 5 °C"


async def test_plugin_outlook_and_nearby(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Sevilla", lat=37.39, lon=-5.98, timezone="UTC")
    assert (await plugin.outlook(loc, NOW))["status"] == "no_climate"
    obs = []
    for y in range(1991, 2021):
        for k in range(-10, 20):
            d = date(y, 7, 10) + timedelta(days=k)
            t = f"{d.isoformat()}T00:00:00Z"
            obs += [Observation("open-meteo", "reanalysis", loc["site_key"], "temperature_2m_max", t, 33.0 + (k % 5)),
                    Observation("open-meteo", "reanalysis", loc["site_key"], "temperature_2m_min", t, 19.0 + (k % 5))]
    await ctx.store.upsert_observations(obs)
    fc = []
    for k in range(7):
        t = iso(NOW.replace(hour=0) + timedelta(days=k))
        fc += [Forecast("open-meteo", "best_match", loc["site_key"], "temperature_2m_max", "daily", iso(NOW), t,
                        41.0 if k < 3 else 34.0),
               Forecast("open-meteo", "best_match", loc["site_key"], "temperature_2m_min", "daily", iso(NOW), t, 21.0)]
    await ctx.store.upsert_forecast_issue(fc)
    o = await plugin.outlook(loc, NOW)
    assert o["status"] == "ok" and o["days"][0]["p95_max"] == pytest.approx(37.0, abs=0.01)
    heat = next(e for e in o["episodes"] if e["kind"] == "heat")
    assert heat["level"] == "red" and heat["days"] == 3                # 41 °C ≥ p99 (37) y ≥ 40 °C
    assert ctx.capabilities["nearby"] == plugin.nearby
    await ctx.http.aclose()
    ctx.store.close()

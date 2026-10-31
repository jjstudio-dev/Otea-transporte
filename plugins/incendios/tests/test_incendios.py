from datetime import timedelta
from pathlib import Path

from dash_core.sdk import Event, Forecast, iso, utcnow
from dash_core.testing import make_ctx
from dt_plugins.incendios import create_plugin
from dt_plugins.incendios.normalize import angle_diff, bearing, level, toward

PLUGIN_DIR = Path(__file__).parents[1]
LOC = {"id": "x", "name": "Casa", "lat": 39.47, "lon": -0.38}


def test_geometry():
    assert round(bearing(39.0, -0.38, 39.47, -0.38)) == 0           # al norte
    assert round(bearing(39.47, -1.0, 39.47, -0.38)) == 90          # al este
    assert angle_diff(350, 10) == 20 and angle_diff(90, 270) == 180


def test_toward_and_level():
    fire_west = {"lat": 39.47, "lon": -0.6}                          # foco al oeste de casa
    assert toward(fire_west, LOC, 270, 6)                            # viento de poniente: va hacia el este
    assert not toward(fire_west, LOC, 90, 6)                         # levante: se aleja
    assert not toward(fire_west, LOC, 270, 1)                        # sin viento apenas
    assert level(8, True) == "red" and level(20, True) == "orange" and level(20, False) == "yellow"
    assert level(40, True) is None


async def test_nearby_uses_fires_and_wind(tmp_path):
    ctx = make_ctx(PLUGIN_DIR, tmp_path)
    plugin = create_plugin()
    plugin.register(ctx)
    loc = await ctx.store.add_location(name="Casa", lat=39.47, lon=-0.38)
    assert await plugin.nearby([loc]) == []
    now = utcnow()
    await ctx.store.upsert_events([Event("firms", "f1", "fire", iso(now - timedelta(hours=2)), lat=39.47, lon=-0.55,
                                         title="Foco VIIRS")])
    hour = now.replace(minute=0, second=0, microsecond=0)
    await ctx.store.upsert_forecast_issue([
        Forecast("open-meteo", "best_match", loc["site_key"], v, "hourly", iso(hour), iso(hour + timedelta(hours=h)), x)
        for h in (0, 1) for v, x in (("wind_direction_10m", 275.0), ("wind_speed_10m", 7.0))])
    (item,) = await plugin.nearby([loc])
    assert item.level == "orange" and "con el viento hacia Casa" in item.title and item.id == "event:firms:f1"
    assert "Viento del O a 25 km/h" in item.detail
    await ctx.http.aclose()
    ctx.store.close()

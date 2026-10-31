"""Capas de NASA GIBS: plantillas WMTS válidas y hora por defecto según el retraso real de cada producto."""

from datetime import UTC, datetime
from pathlib import Path

from dash_core.testing import default_time, load_layers, upstream_url

PLUGIN_DIR = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 20, 17, 26, tzinfo=UTC).timestamp()


def _layers():
    return load_layers(PLUGIN_DIR)


def test_new_layers_and_their_default_time():
    layers = _layers()
    new = {"gibs.imerg_30min", "gibs.sst", "gibs.sst_anomaly", "gibs.aod", "gibs.aerosol_index", "gibs.snow"}
    assert new <= set(layers)
    # Verificado el 2026-10-20 a las 17:26 UTC: la última media hora de IMERG publicada era las 13:30
    assert default_time(layers["gibs.imerg_30min"], NOW) == "2026-10-20T12:00:00Z"
    assert default_time(layers["gibs.sst"], NOW) == "2026-10-18"
    assert default_time(layers["gibs.aod"], NOW) == "2026-10-19"


def test_upstream_urls_follow_wmts_rest_order():
    layers = _layers()
    url = upstream_url(layers["gibs.imerg_30min"], 3, 4, 2, "2026-10-20T12:00:00Z")
    assert url.endswith("/IMERG_Precipitation_Rate_30min/default/2026-10-20T12:00:00Z/"
                        "GoogleMapsCompatible_Level6/3/2/4.png")                 # {z}/{y}/{x}
    for layer in layers.values():
        assert layer.url.startswith("https://gibs.earthdata.nasa.gov/") and "{z}" in layer.url
        assert layer.time == "none" or "{time}" in layer.url

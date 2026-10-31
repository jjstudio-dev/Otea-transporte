"""Normalización pura de respuestas de Open-Meteo (sin E/S; se prueba con fixtures reales)."""

from typing import Any

from dash_core.sdk import Forecast, Observation, norm_iso

CURRENT_VARIABLES = [
    "temperature_2m", "apparent_temperature", "relative_humidity_2m", "precipitation",
    "weather_code", "cloud_cover", "pressure_msl", "wind_speed_10m", "wind_direction_10m",
    "wind_gusts_10m", "is_day",
]
HOURLY_VARIABLES = [
    "temperature_2m", "relative_humidity_2m", "precipitation", "weather_code", "cloud_cover",
    "pressure_msl", "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "cape",
]
DAILY_FORECAST_VARIABLES = [
    "temperature_2m_max", "temperature_2m_min", "precipitation_sum", "wind_gusts_10m_max", "weather_code",
]
ARCHIVE_DAILY_VARIABLES = [
    "temperature_2m_max", "temperature_2m_min", "temperature_2m_mean", "precipitation_sum",
    "wind_gusts_10m_max", "snowfall_sum",
]
ARCHIVE_HOURLY_VARIABLES = [
    "temperature_2m", "relative_humidity_2m", "precipitation", "pressure_msl", "wind_speed_10m",
    "wind_gusts_10m", "cloud_cover",
]
AIR_VARIABLES = [
    "european_aqi", "pm2_5", "pm10", "nitrogen_dioxide", "ozone", "dust", "uv_index",
    "birch_pollen", "grass_pollen", "olive_pollen", "alder_pollen", "mugwort_pollen", "ragweed_pollen",
]
# Ríos (Flood API, GloFAS), verificados el 20-10-2026. Sin río cerca la API responde con todo nulo:
# forecast_records() devuelve [] y la ubicación se marca sin cobertura. El mar está en el addon `mar`.
FLOOD_VARIABLES = ["river_discharge", "river_discharge_max"]
# Modelos verificados el 19-10-2026 (AROME HD solo cubre norte y centro peninsular)
FORECAST_MODELS = [
    "best_match", "ecmwf_ifs025", "ecmwf_aifs025_single", "icon_eu", "gfs_seamless",
    "meteofrance_arome_france_hd", "meteofrance_arpege_europe", "ukmo_global_deterministic_10km",
]

# Unidades de Open-Meteo -> unidades canónicas del core
_UNIT_MAP = {"wmo code": "wmo", "": None}


def _utc_iso(local_gmt_time: str) -> str:
    """Con timezone=GMT Open-Meteo devuelve 'YYYY-MM-DDTHH:MM' en UTC sin sufijo."""
    return local_gmt_time + ":00Z" if len(local_gmt_time) == 16 else local_gmt_time


def normalize_current(raw: dict[str, Any]) -> dict[str, Any]:
    current = raw["current"]
    units = raw.get("current_units", {})
    values = {}
    for name, value in current.items():
        if name in ("time", "interval"):
            continue
        unit = units.get(name)
        values[name] = {"value": value, "unit": _UNIT_MAP.get(unit, unit)}
    return {
        "location": {
            # Coordenadas de la celda del modelo, no las pedidas
            "lat": raw["latitude"],
            "lon": raw["longitude"],
            "elevation_m": raw.get("elevation"),
        },
        "observed_at": _utc_iso(current["time"]),
        "interval_s": current.get("interval"),
        "kind": "model_current",
        "values": values,
    }


def current_observations(raw: dict[str, Any], site_key: str, source: str = "open-meteo") -> list[Observation]:
    n = normalize_current(raw)
    return [Observation(source, "model_current", site_key, var, n["observed_at"], v["value"])
            for var, v in n["values"].items() if isinstance(v["value"], (int, float))]


def _block_series(raw: dict[str, Any], block: str) -> tuple[list[str], dict[str, list]]:
    data = raw.get(block) or {}
    times = [norm_iso(t) for t in data.get("time", [])]
    return times, {k: v for k, v in data.items() if k != "time"}


def forecast_records(raw: dict[str, Any], *, site_key: str, model: str, issued_at: str,
                     source: str = "open-meteo") -> list[Forecast]:
    """Horario + diario de una respuesta de un único modelo. Si todo es nulo, el modelo no cubre el punto."""
    out: list[Forecast] = []
    for block, resolution in (("hourly", "hourly"), ("daily", "daily")):
        times, series = _block_series(raw, block)
        for var, values in series.items():
            for t, v in zip(times, values, strict=False):
                if v is not None:
                    out.append(Forecast(source, model, site_key, var, resolution, issued_at, t, float(v)))
    return out


def archive_observations(raw: dict[str, Any], *, site_key: str, source: str = "open-meteo") -> list[Observation]:
    out: list[Observation] = []
    for block in ("hourly", "daily"):
        times, series = _block_series(raw, block)
        for var, values in series.items():
            for t, v in zip(times, values, strict=False):
                if v is not None:
                    out.append(Observation(source, "reanalysis", site_key, var, t, float(v)))
    return out


def geocode_results(raw: dict[str, Any]) -> list[dict[str, Any]]:
    return [{
        "name": r.get("name"), "lat": r.get("latitude"), "lon": r.get("longitude"),
        "country": r.get("country"), "country_code": r.get("country_code"), "admin1": r.get("admin1"),
        "admin2": r.get("admin2"), "timezone": r.get("timezone") or "UTC", "elevation_m": r.get("elevation"),
        "population": r.get("population"), "feature_code": r.get("feature_code"),
    } for r in raw.get("results") or []]

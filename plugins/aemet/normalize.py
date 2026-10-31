"""AEMET OpenData: observación convencional (todas las estaciones, últimas 24 h). Puro, sin E/S."""

from typing import Any

from dash_core.sdk import Observation, norm_iso, station_key

SOURCE = "aemet"
# Campo AEMET -> variable canónica (unidades: °C, %, mm, m/s, grados, hPa)
FIELDS = {
    "ta": "temperature_2m", "tamax": "temperature_2m_max_1h", "tamin": "temperature_2m_min_1h",
    "hr": "relative_humidity_2m", "prec": "precipitation", "vv": "wind_speed_10m", "dv": "wind_direction_10m",
    "vmax": "wind_gusts_10m", "pres": "surface_pressure", "pres_nmar": "pressure_msl", "vis": "visibility_km",
    "nieve": "snow_depth_cm", "ts": "soil_temperature_0cm", "inso": "sunshine_h",
}


def normalize_observations(rows: list[dict[str, Any]]) -> tuple[list[Observation], dict[str, dict]]:
    obs: list[Observation] = []
    stations: dict[str, dict] = {}
    for r in rows:
        idema, fint = r.get("idema"), r.get("fint")
        if not idema or not fint:
            continue
        at = norm_iso(fint)
        site = station_key(SOURCE, idema)
        stations[idema] = {"id": idema, "site_key": site, "name": r.get("ubi"), "lat": r.get("lat"),
                           "lon": r.get("lon"), "elevation_m": r.get("alt"), "last": at}
        for field, var in FIELDS.items():
            v = r.get(field)
            if isinstance(v, (int, float)):
                obs.append(Observation(SOURCE, "measured", site, var, at, float(v)))
    return obs, stations

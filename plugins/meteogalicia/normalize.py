"""MeteoGalicia: observación horaria de la red de estaciones de Galicia. Normalización pura (sin E/S)."""

from typing import Any

from dash_core.sdk import Observation, norm_iso, station_key

SOURCE = "meteogalicia"
MISSING = -9999.0            # valor de «sin dato» (con código de validación 9)
# Código MeteoGalicia → variable canónica (°C, %, mm, m/s, grados, hPa, h)
PARAMS = {
    "TA_AVG_1.5m": "temperature_2m", "TA_MAX_1.5m": "temperature_2m_max_1h", "TA_MIN_1.5m": "temperature_2m_min_1h",
    "HR_AVG_1.5m": "relative_humidity_2m", "PP_SUM_1.5m": "precipitation", "PR_AVG_1.5m": "surface_pressure",
    "PRED_AVG_1.5m": "pressure_msl", "DV_AVG_10m": "wind_direction_10m", "VV_RACHA_10m": "wind_gusts_10m",
    "HSOL_SUM_1.5m": "sunshine_h",
}


def parse_stations(payload: dict[str, Any]) -> dict[int, dict]:
    """Listado de estaciones → {id: ficha con coordenadas}. Sin posición no sirve para el mapa."""
    out = {}
    for s in (payload or {}).get("listaEstacionsMeteo") or []:
        if isinstance(s.get("lat"), int | float) and isinstance(s.get("lon"), int | float) and s.get("idEstacion"):
            out[s["idEstacion"]] = {"id": str(s["idEstacion"]), "site_key": station_key(SOURCE, s["idEstacion"]),
                                    "name": s.get("estacion"), "lat": s["lat"], "lon": s["lon"],
                                    "elevation_m": s.get("altitude"), "municipality": s.get("concello"),
                                    "province": s.get("provincia")}
    return out


def normalize_observations(payload: dict[str, Any], stations: dict[int, dict]) -> tuple[list[Observation], dict]:
    """Últimas horas por estación → observaciones y, por estación, su último instante (para el GeoJSON)."""
    obs: list[Observation] = []
    latest: dict[str, dict] = {}
    for e in (payload or {}).get("listHorarios") or []:
        station = stations.get(e.get("idEstacion"))
        if station is None:
            continue
        for moment in e.get("listaInstantes") or []:
            at = norm_iso(moment["instanteLecturaUTC"] + "Z")
            values = {}
            for m in moment.get("listaMedidas") or []:
                var, value = PARAMS.get(m.get("codigoParametro")), m.get("valor")
                if var is None or not isinstance(value, int | float) or value == MISSING:
                    continue
                quality = "ok" if m.get("lnCodigoValidacion") == 1 else "doubtful"
                obs.append(Observation(SOURCE, "measured", station["site_key"], var, at, float(value), quality))
                values[var] = float(value)
            if values and at >= latest.get(station["id"], {}).get("last", ""):
                latest[station["id"]] = {**station, "last": at, "values": values}
    return obs, latest

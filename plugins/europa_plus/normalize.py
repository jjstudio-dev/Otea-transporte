"""Otea Plus: normalización pura (sin E/S) de Open-Meteo en lote y de los avisos de Meteoalarm por país."""

from datetime import UTC, datetime, timedelta

from dash_core.sdk import alert_from_cap, iso, parse_iso

LEVEL_RANK = {"yellow": 1, "orange": 2, "red": 3}
CURRENT = "temperature_2m,weather_code,wind_speed_10m,wind_gusts_10m"
DAILY = "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code,wind_gusts_10m_max"
DAYS = 3

# ISO 3166-1 alfa-2 → feed de Meteoalarm (verificados el 2026-10-29; Macedonia del Norte da 404)
FEEDS = {
    "AT": "austria", "BE": "belgium", "BA": "bosnia-herzegovina", "BG": "bulgaria", "HR": "croatia", "CY": "cyprus",
    "CZ": "czechia", "DK": "denmark", "EE": "estonia", "FI": "finland", "FR": "france", "DE": "germany",
    "GR": "greece", "HU": "hungary", "IS": "iceland", "IE": "ireland", "IT": "italy", "LV": "latvia",
    "LT": "lithuania", "LU": "luxembourg", "MT": "malta", "MD": "moldova", "ME": "montenegro", "NL": "netherlands",
    "NO": "norway", "PL": "poland", "PT": "portugal", "RO": "romania", "RS": "serbia", "SK": "slovakia",
    "SI": "slovenia", "ES": "spain", "SE": "sweden", "CH": "switzerland", "UA": "ukraine", "GB": "united-kingdom",
}


def scope_cities(catalog: dict, alcance: str, min_pop_europa: int = 0, min_pop_mundo: int = 0) -> list[dict]:
    """Ciudades del alcance elegido: `europa` solo las europeas; `mundo` todas. Las capitales entran siempre; el resto,
    si su población (área metropolitana) llega al umbral de su región."""
    floor = {"europa": min_pop_europa, "mundo": min_pop_mundo}
    return [c for c in catalog.get("cities") or []
            if (alcance == "mundo" or c["region"] == "europa") and (c["capital"] or c["pop"] >= floor[c["region"]])]


def _at(values, i):
    return values[i] if isinstance(values, list) and i < len(values) else None


def weather_rows(batch: list | dict, cities: list[dict]) -> dict[str, dict]:
    """Respuesta de Open-Meteo con varias coordenadas (una lista, en el mismo orden) → {id de ciudad: resumen}.

    Resumen corto: el tiempo ahora y 3 días (máxima, mínima, lluvia, rachas, código WMO). Unidades SI; `None` si falta.
    La hora actual llega en hora local: se pasa a UTC con el desfase que da la propia respuesta."""
    if isinstance(batch, dict):             # con una sola coordenada Open-Meteo devuelve un objeto
        batch = [batch]
    out: dict[str, dict] = {}
    for city, item in zip(cities, batch, strict=False):
        cur, daily = item.get("current") or {}, item.get("daily") or {}
        try:
            offset = timedelta(seconds=int(item.get("utc_offset_seconds") or 0))
            observed = iso(parse_iso(cur["time"] + ":00Z") - offset)
        except (KeyError, TypeError, ValueError):
            observed = None
        days = [{"date": d, "tmax_c": _at(daily.get("temperature_2m_max"), i),
                 "tmin_c": _at(daily.get("temperature_2m_min"), i), "precip_mm": _at(daily.get("precipitation_sum"), i),
                 "code": _at(daily.get("weather_code"), i), "gust_ms": _at(daily.get("wind_gusts_10m_max"), i)}
                for i, d in enumerate(daily.get("time") or [])][:DAYS]
        out[city["id"]] = {"observed_at": observed, "temp_c": cur.get("temperature_2m"),
                           "code": cur.get("weather_code"), "wind_ms": cur.get("wind_speed_10m"),
                           "gust_ms": cur.get("wind_gusts_10m"), "days": days}
    return out


def country_alerts(feed: dict, now: datetime | None = None) -> dict:
    """Feed de un país → su peor aviso vigente. Meteoalarm no da polígonos, solo zonas: el aviso es del país, no de
    una ciudad. `level` es `yellow`, `orange`, `red` o `None`; `hazards` lleva hasta 4 peligros distintos, del más grave
    al menos; `areas` cuenta las zonas afectadas."""
    now = now or datetime.now(UTC)
    found: dict[tuple, int] = {}                    # (peligro, nivel) → zonas
    zones: set[str] = set()
    for w in feed.get("warnings") or []:
        try:
            a = alert_from_cap(w.get("alert") or {}, "meteoalarm")
        except (KeyError, TypeError, ValueError):
            continue
        if a.level not in LEVEL_RANK or a.status != "actual" or a.msg_type == "cancel":
            continue
        start = parse_iso(a.onset or a.sent)
        if not start <= now < parse_iso(a.expires):
            continue
        key = (a.hazard or "otro", a.level)
        for area in a.areas or [{}]:
            name = area.get("name") or "?"
            found[key] = found.get(key, 0) + (name not in zones)
            zones.add(name)
    worst: dict[str, str] = {}                      # un peligro, una vez: con su nivel más alto
    for hazard, level in found:
        if LEVEL_RANK[level] > LEVEL_RANK.get(worst.get(hazard), 0):
            worst[hazard] = level
    ranked = sorted(worst.items(), key=lambda kv: (-LEVEL_RANK[kv[1]], kv[0]))
    return {"level": ranked[0][1] if ranked else None, "areas": len(zones),
            "hazards": [{"hazard": h, "level": lv} for h, lv in ranked[:4]]}


def attach_alerts(rows: dict[str, dict], cities: list[dict], alerts: dict[str, dict]) -> list[dict]:
    """Une el tiempo y el aviso de su país a cada ciudad. `alert` es `null` si el país no publica en Meteoalarm."""
    items = []
    for c in cities:
        row = rows.get(c["id"])
        if row is None:
            continue
        items.append({**{k: c[k] for k in ("id", "name", "country", "iso2", "lat", "lon", "pop", "capital", "region")},
                      **row, "alert": alerts.get(c["iso2"])})
    return items


def highlights(items: list[dict]) -> dict:
    """Lo más llamativo de un vistazo: ciudades más calurosas, frías y ventosas, y países con más aviso."""
    def top(key, reverse, n=3):
        ranked = sorted((i for i in items if i.get(key) is not None), key=lambda i: i[key], reverse=reverse)[:n]
        return [{"id": i["id"], "name": i["name"], "country": i["country"], "iso2": i["iso2"], key: i[key]}
                for i in ranked]

    by_country: dict[str, dict] = {}
    for i in items:
        a = i.get("alert")
        if a and a.get("level") and i["iso2"] not in by_country:
            by_country[i["iso2"]] = {"iso2": i["iso2"], "country": i["country"], **a}
    alerts = sorted(by_country.values(), key=lambda a: (-LEVEL_RANK[a["level"]], -a["areas"]))
    return {"hottest": top("temp_c", True), "coldest": top("temp_c", False), "windiest": top("gust_ms", True),
            "alerts": alerts[:8]}

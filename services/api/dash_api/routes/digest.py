"""/v1/digest: el parte del día de cada ubicación.

Se calcula al pedirlo, así siempre está al día: la hora del parte (Ajustes → Páginas, 08:00 por defecto) solo decide
desde cuándo lo destaca el Panel. Junta la previsión de hoy y mañana (mejor modelo), lo importante cerca
 y una línea de España y el mundo, en frases cortas con las unidades de las preferencias.
"""

from datetime import timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request

from dash_core.envelope import envelope
from dash_core.responses import ok
from dash_core.timeutil import iso, parse_iso, utcnow

from ._common import get_location
from .nearby import collect
from .prefs import load_prefs

router = APIRouter(tags=["digest"])

SKY = {0: "despejado", 1: "casi despejado", 2: "con nubes y claros", 3: "cubierto", 45: "con niebla", 48: "con niebla",
       51: "con llovizna", 53: "con llovizna", 55: "con llovizna", 56: "con llovizna helada", 57: "con llovizna helada",
       61: "con lluvia débil", 63: "con lluvia", 65: "con lluvia fuerte", 66: "con lluvia helada",
       67: "con lluvia helada",
       71: "con nieve débil", 73: "con nieve", 75: "con nieve fuerte", 77: "con granizo menudo", 80: "con chubascos",
       81: "con chubascos", 82: "con chubascos fuertes", 85: "con chubascos de nieve", 86: "con chubascos de nieve",
       95: "con tormentas", 96: "con tormentas y granizo", 99: "con tormentas y granizo"}
LEVEL_ES = {"yellow": "amarillo", "orange": "naranja", "red": "rojo"}


def _temp(c: float | None, unit: str) -> str:
    if c is None:
        return "–"
    return f"{round(c * 9 / 5 + 32)} °F" if unit == "f" else f"{round(c)} °C"


def _wind(ms: float | None, unit: str) -> str:
    if ms is None:
        return "–"
    factor, label = {"kmh": (3.6, "km/h"), "ms": (1, "m/s"), "kn": (1.943844, "nudos")}[unit]
    return f"{round(ms * factor)} {label}"


def day_text(day: dict, hours_rain: list[str], display: dict) -> str:
    """Frase del día: cielo, máxima y mínima, lluvia (cuánta y cuándo) y rachas."""
    sky = SKY.get(day.get("weather_code"), "")
    parts = [f"{sky.capitalize() or 'Tiempo'}, máxima de {_temp(day.get('max'), display['temperature'])}"
             f" y mínima de {_temp(day.get('min'), display['temperature'])}"]
    rain = day.get("rain") or 0
    if rain >= 0.5:
        when = f" ({hours_rain[0]}–{hours_rain[-1]} h)" if hours_rain else ""
        parts.append(f"lluvia de {rain:.0f} mm{when}" if rain >= 1 else f"algo de lluvia{when}")
    else:
        parts.append("sin lluvia")
    gust = day.get("gust")
    if gust is not None and gust >= 14:          # ≥ 50 km/h
        parts.append(f"rachas de hasta {_wind(gust, display['wind'])}")
    return ", ".join(parts) + "."


async def location_digest(app_state, loc: dict, display: dict) -> dict:
    store = app_state.store
    tz = ZoneInfo(loc.get("timezone") or "UTC")
    now = utcnow()
    today = now.astimezone(tz).date()
    daily = (await store.latest_forecast(loc["site_key"], ["temperature_2m_max", "temperature_2m_min",
                                                            "precipitation_sum", "wind_gusts_10m_max", "weather_code"],
                                         resolution="daily", models=["best_match"],
                                         start=iso(now - timedelta(days=1)), end=iso(now + timedelta(days=3))))
    series = (daily.get("best_match") or {}).get("series", {})

    def day(d) -> dict | None:
        key = d.isoformat()
        pick = {v: next((p[1] for p in series.get(v, []) if p[0].startswith(key)), None) for v in series}
        if all(v is None for v in pick.values()):
            return None
        return {"date": key, "max": pick.get("temperature_2m_max"), "min": pick.get("temperature_2m_min"),
                "rain": pick.get("precipitation_sum"), "gust": pick.get("wind_gusts_10m_max"),
                "weather_code": pick.get("weather_code")}

    hourly = (await store.latest_forecast(loc["site_key"], ["precipitation"], models=["best_match"], start=iso(now),
                                          end=iso(now + timedelta(hours=30)))).get("best_match") or {}
    rain_hours = [parse_iso(t).astimezone(tz).strftime("%H")
                  for t, v in hourly.get("series", {}).get("precipitation", [])
                  if v and v >= 0.2 and parse_iso(t).astimezone(tz).date() == today]
    d0, d1 = day(today), day(today + timedelta(days=1))
    near, _, _ = await collect(app_state, [loc], min_level="yellow", limit=5)
    lines = []
    if d0:
        lines.append(f"Hoy en {loc['name']}: {day_text(d0, rain_hours, display)}")
    if near:
        worst = near[0]
        n = len(near)
        lines.append(f"Atención: {n} {'aviso' if n == 1 else 'avisos'} cerca; el más importante, {worst.title} "
                     f"({LEVEL_ES.get(worst.level, worst.level)}).")
    else:
        lines.append("Sin avisos ni alertas cerca.")
    if d1:
        lines.append(f"Mañana: {day_text(d1, [], display)}")
    return {"location_id": loc["id"], "name": loc["name"], "today": d0, "tomorrow": d1, "rain_hours": rain_hours,
            "nearby": [it.to_dict() for it in near], "lines": lines}


async def world_line(app_state) -> str | None:
    store = app_state.store
    since = iso(utcnow() - timedelta(hours=24))
    rows = await store.query_events(start=since, limit=2000)
    big = [r for r in rows if (r.get("type") == "earthquake" and (r.get("magnitude") or 0) >= 6)
           or (r.get("properties") or {}).get("alert") in ("orange", "red")]
    official = [a for a in await store.query_alerts(active_at=iso(utcnow())) if a.get("level") in ("orange", "red")]
    bits = []
    if official:
        n = len(official)
        bits.append(f"{n} {'aviso oficial' if n == 1 else 'avisos oficiales'} naranja o rojo "
                    f"{'vigente' if n == 1 else 'vigentes'}")
    if big:
        n = len(big)
        bits.append(f"{n} {'gran suceso' if n == 1 else 'grandes sucesos'} en el mundo en 24 h "
                    "(terremotos de magnitud 6 o más y alertas GDACS)")
    return ("España y mundo: " + "; ".join(bits) + ".") if bits else None


@router.get("/digest", responses=ok(dict), summary="Parte del día de tus ubicaciones (previsión, avisos y mundo)")
async def digest(request: Request, location_id: str | None = None):
    store = request.app.state.store
    prefs = await load_prefs(store)
    locations = [await get_location(request, location_id)] if location_id else await store.list_locations()
    items = [await location_digest(request.app.state, loc, prefs.display.model_dump()) for loc in locations]
    return envelope({"generated_at": iso(utcnow()), "time": prefs.panel.digest_time,
                     "enabled": prefs.panel.digest_enabled, "locations": items,
                     "world": await world_line(request.app.state)})

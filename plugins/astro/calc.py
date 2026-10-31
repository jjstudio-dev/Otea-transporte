"""Cálculos astronómicos puros con skyfield: sin red una vez cargada la efeméride.

Todo recibe la efeméride (`de421.bsp` o un extracto) y devuelve instantes ISO UTC con 'Z'.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from skyfield import almanac
from skyfield.api import EarthSatellite, load, wgs84

from dash_core.sdk import iso

TS = load.timescale(builtin=True)   # tabla de segundos intercalares incluida: no descarga nada

PHASES = ("luna nueva", "cuarto creciente", "luna llena", "cuarto menguante")
TWILIGHT_LEVELS = {0: "noche", 1: "astronómico", 2: "náutico", 3: "civil", 4: "día"}


def _iso(t) -> str:
    return iso(t.utc_datetime())


def _window(day: date, tz: str):
    zone = ZoneInfo(tz)
    start = datetime.combine(day, time(0), zone)
    return TS.from_datetime(start), TS.from_datetime(start + timedelta(days=1))


def phase_name(angle_deg: float) -> str:
    """Nombre de la fase a partir del ángulo (0 = nueva, 90 = creciente, 180 = llena, 270 = menguante)."""
    a = angle_deg % 360
    if a < 10 or a >= 350:
        return "luna nueva"
    if a < 80:
        return "creciente"
    if a < 100:
        return "cuarto creciente"
    if a < 170:
        return "gibosa creciente"
    if a < 190:
        return "luna llena"
    if a < 260:
        return "gibosa menguante"
    if a < 280:
        return "cuarto menguante"
    return "menguante"


def sun_moon(eph, lat: float, lon: float, day: date, tz: str = "UTC") -> dict:
    """Sol, crepúsculos y luna del día local `day` en (lat, lon)."""
    t0, t1 = _window(day, tz)
    topos = wgs84.latlon(lat, lon)
    observer = eph["earth"] + topos
    sun, moon = eph["sun"], eph["moon"]

    def first(times):
        return _iso(times[0]) if len(times) else None

    rise_t, rise_ok = almanac.find_risings(observer, sun, t0, t1)
    set_t, set_ok = almanac.find_settings(observer, sun, t0, t1)
    transit_t, transit_kind = almanac.find_discrete(t0, t1, almanac.meridian_transits(eph, sun, topos))
    noon = [t for t, kind in zip(transit_t, transit_kind, strict=True) if kind == 1]   # 1 = paso superior
    # Transiciones de crepúsculo: el nivel nuevo dice qué empieza (al amanecer sube, al anochecer baja)
    times, levels = almanac.find_discrete(t0, t1, almanac.dark_twilight_day(eph, topos))
    twilight: dict[str, str] = {}
    prev = int(almanac.dark_twilight_day(eph, topos)(t0))
    for t, level in zip(times, levels, strict=True):
        level = int(level)
        if level > prev:   # amanecer: empieza el nivel `level`
            name = {1: "astronomical_dawn", 2: "nautical_dawn", 3: "civil_dawn"}.get(level)
        else:              # anochecer: termina el nivel `prev`
            name = {3: "civil_dusk", 2: "nautical_dusk", 1: "astronomical_dusk"}.get(prev)
        if name:
            twilight.setdefault(name, _iso(t))
        prev = level

    m_rise, m_rise_ok = almanac.find_risings(observer, moon, t0, t1)
    m_set, m_set_ok = almanac.find_settings(observer, moon, t0, t1)
    mid = TS.tt_jd((t0.tt + t1.tt) / 2)
    angle = float(almanac.moon_phase(eph, mid).degrees)
    sunrise, sunset = first(rise_t[rise_ok]), first(set_t[set_ok])
    day_length = None
    if sunrise and sunset:
        day_length = int((datetime.fromisoformat(sunset[:-1]) - datetime.fromisoformat(sunrise[:-1])).total_seconds())
    polar = None
    if not sunrise and not sunset:   # sin orto ni ocaso: día o noche polar
        polar = "día" if float(observer.at(mid).observe(sun).apparent().altaz()[0].degrees) > 0 else "noche"
    return {
        "date": day.isoformat(), "timezone": tz, "lat": lat, "lon": lon,
        "sun": {"rise": sunrise, "set": sunset, "noon": first(noon), "day_length_s": day_length, "polar": polar},
        "twilight": twilight,
        "moon": {"rise": first(m_rise[m_rise_ok]), "set": first(m_set[m_set_ok]), "phase_angle_deg": round(angle, 1),
                 "phase": phase_name(angle),
                 "illuminated": round(float(almanac.fraction_illuminated(eph, "moon", mid)), 3)},
    }


def next_moon_phases(eph, start: datetime, days: int = 35) -> list[dict]:
    t0 = TS.from_datetime(start.astimezone(UTC))
    times, phases = almanac.find_discrete(t0, TS.from_datetime(start.astimezone(UTC) + timedelta(days=days)),
                                          almanac.moon_phases(eph))
    return [{"at": _iso(t), "phase": PHASES[int(p)]} for t, p in zip(times, phases, strict=True)]


def passes(eph, tle: dict, lat: float, lon: float, start: datetime, hours: int = 24,
           min_elevation: float = 10.0) -> list[dict]:
    """Pasos de un satélite: salida, culminación y puesta; `visible` si el satélite está iluminado por el
    Sol mientras el observador está a oscuras (Sol por debajo de -6°), es decir, si se ve a simple vista."""
    sat = EarthSatellite(tle["line1"], tle["line2"], tle.get("name"), TS)
    topos = wgs84.latlon(lat, lon)
    t0 = TS.from_datetime(start.astimezone(UTC))
    t1 = TS.from_datetime(start.astimezone(UTC) + timedelta(hours=hours))
    times, events = sat.find_events(topos, t0, t1, altitude_degrees=min_elevation)
    observer = eph["earth"] + topos
    out, current = [], None
    for t, ev in zip(times, events, strict=True):
        if ev == 0:
            current = {"rise": _iso(t)}
        elif ev == 1 and current is not None:
            alt, az, _ = (sat - topos).at(t).altaz()
            sun_alt = observer.at(t).observe(eph["sun"]).apparent().altaz()[0].degrees
            current.update(culmination=_iso(t), max_elevation_deg=round(float(alt.degrees), 1),
                           azimuth_deg=round(float(az.degrees), 1),
                           visible=bool(sat.at(t).is_sunlit(eph)) and float(sun_alt) < -6)
        elif ev == 2 and current is not None and "culmination" in current:
            current["set"] = _iso(t)
            out.append(current)
            current = None
    return [{"name": tle.get("name"), "norad": tle.get("norad"), **p} for p in out]


def sky_now(eph, lat: float, lon: float, when: datetime, tle: dict | None = None) -> dict:
    """Dónde están ahora el Sol, la Luna y, si hay elementos orbitales, un satélite visto desde (lat, lon): acimut
    (0° = norte, hacia el este) y elevación en grados. Para la vista de cielo con realidad aumentada de la web."""
    topos = wgs84.latlon(lat, lon)
    t = TS.from_datetime(when.astimezone(UTC))
    observer = (eph["earth"] + topos).at(t)

    def look(body) -> dict:
        alt, az, dist = observer.observe(body).apparent().altaz()
        return {"azimuth_deg": round(float(az.degrees), 1), "elevation_deg": round(float(alt.degrees), 1),
                "distance_km": round(float(dist.km))}

    moon = look(eph["moon"])
    moon["illumination_pct"] = round(float(almanac.fraction_illuminated(eph, "moon", t)) * 100)
    out = {"at": _iso(t), "sun": look(eph["sun"]), "moon": moon, "satellite": None}
    if tle:
        sat = EarthSatellite(tle["line1"], tle["line2"], tle.get("name"), TS)
        alt, az, dist = (sat - topos).at(t).altaz()
        out["satellite"] = {"name": tle.get("name"), "norad": tle.get("norad"),
                            "azimuth_deg": round(float(az.degrees), 1), "elevation_deg": round(float(alt.degrees), 1),
                            "distance_km": round(float(dist.km)), "sunlit": bool(sat.at(t).is_sunlit(eph))}
    return out

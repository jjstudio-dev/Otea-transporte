"""Normalización pura de la ficha de ciudad (sin E/S): Nominatim, Wikidata, Wikipedia y Overpass."""

import math
import re
from urllib.parse import quote

# Servicios útiles en una emergencia: (clave, etiqueta OSM, valor, radio en metros, nombre en la web)
SERVICES = (
    ("hospital", "amenity", "hospital", 10000, "Hospitales"),
    ("fire_station", "amenity", "fire_station", 10000, "Bomberos"),
    ("police", "amenity", "police", 5000, "Policía"),
    ("pharmacy", "amenity", "pharmacy", 3000, "Farmacias"),
    ("fuel", "amenity", "fuel", 3000, "Gasolineras"),
    ("defibrillator", "emergency", "defibrillator", 3000, "Desfibriladores"),
    ("assembly_point", "emergency", "assembly_point", 5000, "Puntos de reunión"),
)
NEAREST = 3
_QID = re.compile(r"^Q\d{1,12}$")

# Qué es cada servicio y para qué sirve (lo que la web enseña bajo el título)
HELP = {
    "defibrillator": "Desfibrilador (DEA): aparato para reanimar a una persona en parada cardíaca. Llama antes al 112: "
                     "te guían y te dicen si hay uno cerca. Funciona solo con las instrucciones de voz.",
    "assembly_point": "Lugar señalizado donde concentrarse tras una evacuación (incendio, inundación, terremoto…) "
                      "para que te cuenten y te atiendan. Solo se usa si Protección Civil o el 112 lo indican.",
}
# Teléfono oficial cuando OpenStreetMap no trae el del sitio: solo donde existe uno nacional que sirve de verdad
FALLBACK_PHONE = {
    "hospital": ("061", "Urgencias sanitarias (según comunidad)"),
    "fire_station": ("112", "Emergencias"),
    "police": ("091", "Policía Nacional"),
}
_ACCESS = {"yes": "público", "permissive": "público", "customers": "solo clientes", "private": "privado",
           "no": "no accesible", "emergency": "solo emergencias"}
_FOR = {"fire": "incendio", "flood": "inundación", "tsunami": "tsunami", "earthquake": "terremoto",
        "storm": "tormenta", "tornado": "tornado", "landslide": "desprendimiento", "chemical": "accidente químico"}


def _tag(tags: dict, *keys: str) -> str | None:
    for key in keys:
        value = str(tags.get(key) or "").split(";")[0].strip()
        if value:
            return value
    return None


def _address(tags: dict) -> str | None:
    street = _tag(tags, "addr:street")
    if not street:
        return None         # un código postal suelto no dice dónde está
    first = " ".join(x for x in (street, _tag(tags, "addr:housenumber")) if x)
    return ", ".join(x for x in (first or None, _tag(tags, "addr:postcode"), _tag(tags, "addr:city")) if x) or None


def _where(key: str, tags: dict) -> str | None:
    """Dónde está exactamente, dicho con lo que sabe OSM: «en el vestíbulo», «planta 1», «dentro del edificio»."""
    if key == "assembly_point":
        raw = [x.strip() for x in str(tags.get("assembly_point:for") or "").split(";") if x.strip()]
        wanted = [_FOR.get(x, x) for x in raw]
        return f"Para: {', '.join(wanted)}" if wanted else None
    if key != "defibrillator":
        return None
    parts = [_tag(tags, "defibrillator:location", "defibrillator:location:es", "description")]
    if tags.get("level"):
        parts.append(f"planta {_tag(tags, 'level')}")
    if tags.get("indoor") == "yes" and not parts[0]:
        parts.append("dentro de un edificio")
    elif tags.get("indoor") == "no":
        parts.append("en la calle")
    return ", ".join(p for p in parts if p) or None


def overpass_query(lat: float, lon: float) -> str:
    parts = "".join(f"  nwr(around:{r},{lat:.5f},{lon:.5f})[{k}={v}];\n" for _, k, v, r, _ in SERVICES)
    return f"[out:json][timeout:50];\n(\n{parts});\nout center tags qt;"


def wikidata_query(qid: str) -> str:
    if not _QID.match(qid):
        raise ValueError(f"identificador de Wikidata inválido: {qid!r}")
    e = f"wd:{qid}"
    return ("SELECT ?pop ?popDate ?area ?ele ?image ?descr WHERE {"
            f" OPTIONAL {{ {e} p:P1082 ?ps . ?ps ps:P1082 ?pop ; wikibase:rank wikibase:PreferredRank ."
            " OPTIONAL { ?ps pq:P585 ?popDate . } }"
            f" OPTIONAL {{ {e} wdt:P2046 ?area . }} OPTIONAL {{ {e} wdt:P2044 ?ele . }}"
            f" OPTIONAL {{ {e} wdt:P18 ?image . }}"
            f" OPTIONAL {{ {e} schema:description ?descr . FILTER(lang(?descr) = \"es\") }} }} LIMIT 1")


def _num(value) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def place_from_nominatim(payload: dict) -> dict:
    tags, addr = payload.get("extratags") or {}, payload.get("address") or {}
    other = str(tags.get("wikipedia", ""))
    wp = tags.get("wikipedia:es") or (other[3:] if other.startswith("es:") else None)
    pop = _num(tags.get("population"))
    return {
        "name": payload.get("name") or payload.get("display_name"),
        "display_name": payload.get("display_name"),
        "kind": payload.get("addresstype"),
        "country_code": (addr.get("country_code") or "").upper() or None,
        "region": addr.get("state"), "province": addr.get("state_district") or addr.get("province"),
        "osm": {"type": payload.get("osm_type"), "id": payload.get("osm_id")},
        "wikidata": tags.get("wikidata") if _QID.match(tags.get("wikidata") or "") else None,
        "wikipedia_title": wp, "website": tags.get("website"),
        "population": int(pop) if pop is not None else None, "population_date": tags.get("population:date"),
        "elevation_m": _num(tags.get("ele")), "ine": tags.get("ine:municipio"),
    }


def wikidata_facts(payload: dict) -> dict:
    rows = (payload.get("results") or {}).get("bindings") or []
    if not rows:
        return {}
    row = {k: v.get("value") for k, v in rows[0].items()}
    image = row.get("image")
    file = image.rsplit("/Special:FilePath/", 1)[-1] if image and "/Special:FilePath/" in image else None
    pop = _num(row.get("pop"))
    return {"population": int(pop) if pop is not None else None,
            "population_date": (row.get("popDate") or "")[:10] or None, "area_km2": _num(row.get("area")),
            "elevation_m": _num(row.get("ele")), "description": row.get("descr"), "image_file": file}


def commons_thumb_url(file: str, width: int = 480) -> str:
    """URL de la miniatura de un fichero de Commons (redirige a thumb.wikimedia.org)."""
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(file, safe='%')}?width={width}"


_TAGS = re.compile(r"<[^>]+>")


def image_credit(payload: dict, file: str) -> dict | None:
    """API de Commons (imageinfo/extmetadata) -> {author, license, license_url, page}: lo exige CC BY/BY-SA."""
    pages = (payload.get("query") or {}).get("pages") or []
    info = ((pages[0].get("imageinfo") or [{}])[0].get("extmetadata") or {}) if pages else {}
    if not info:
        return None
    val = lambda k: (info.get(k) or {}).get("value")  # noqa: E731
    author = _TAGS.sub("", val("Artist") or "").strip() or None
    return {"author": author, "license": val("LicenseShortName"), "license_url": val("LicenseUrl"),
            "page": f"https://commons.wikimedia.org/wiki/File:{file}"}


def wikipedia_summary(payload: dict) -> dict:
    page = ((payload.get("content_urls") or {}).get("desktop") or {}).get("page")
    return {"title": payload.get("title"), "extract": payload.get("extract"), "url": page,
            "description": payload.get("description")}


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371008.8 * 2 * math.asin(math.sqrt(min(1.0, a)))


def services(payload: dict, lat: float, lon: float) -> dict:
    """Overpass -> {clave: {label, radius_m, count, nearest: [{name, lat, lon, distance_m, phone}]}}."""
    fallback = {k: {"number": n, "label": t} for k, (n, t) in FALLBACK_PHONE.items()}
    out = {key: {"label": label, "radius_m": r, "count": 0, "nearest": [], "help": HELP.get(key),
                 "fallback_phone": fallback.get(key)} for key, _, _, r, label in SERVICES}
    found: dict[str, list] = {key: [] for key in out}
    for el in payload.get("elements", []):
        tags = el.get("tags") or {}
        center = el.get("center") or {}
        plat, plon = el.get("lat", center.get("lat")), el.get("lon", center.get("lon"))
        if plat is None or plon is None:
            continue
        for key, k, v, radius, _ in SERVICES:
            if key == "hospital" and tags.get("healthcare") not in (None, "hospital"):
                continue        # centros de salud y de especialidades mal etiquetados como hospital
            if tags.get(k) == v:
                if key == "defibrillator" and tags.get("access") in ("private", "no"):
                    continue        # un desfibrilador al que no puedes acceder no sirve en una emergencia
                d = _distance_m(lat, lon, plat, plon)
                if d <= radius * 1.05:      # Overpass mide desde el contorno: margen pequeño
                    access = tags.get("access") or tags.get("defibrillator:access") or None
                    found[key].append({
                        "name": tags.get("name") or (tags.get("operator") if key == "defibrillator" else None),
                        "lat": round(plat, 5), "lon": round(plon, 5), "distance_m": round(d),
                        "phone": _tag(tags, "phone", "contact:phone", "contact:mobile", "mobile"),
                        "emergency": tags.get("emergency") == "yes" or None,
                        "address": _address(tags), "where": _where(key, tags),
                        "opening_hours": _tag(tags, "opening_hours"),
                        "website": _tag(tags, "website", "contact:website"),
                        "operator": _tag(tags, "operator") if tags.get("name") else None,
                        "access": _ACCESS.get(access, access)})
    for key, items in found.items():
        items.sort(key=lambda i: i["distance_m"])
        unique: list[dict] = []
        for item in items:      # un mismo sitio con varios elementos (edificios de un hospital, nodo y área)
            if not any(item["name"] and item["name"] == u["name"]
                       and _distance_m(item["lat"], item["lon"], u["lat"], u["lon"]) < 500 for u in unique):
                unique.append(item)
        out[key]["count"] = len(unique)
        # Primero los que se pueden identificar (nombre) o localizar (dónde está, dirección); después los anónimos.
        # El desfibrilador, siempre por distancia: ahí cada metro cuenta
        known = [i for i in unique if key != "defibrillator" and (i["name"] or i["where"] or i["address"])]
        out[key]["nearest"] = (known + [i for i in unique if i not in known])[:NEAREST]
    return out

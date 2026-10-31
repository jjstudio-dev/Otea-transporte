"""Genera las ciudades y los polígonos de la edición Pages (una vez; el resultado se commitea).

Uso: python tools/pages_cities.py --natural-earth <ne_10m_admin_1_states_provinces.geojson>

Escribe en infrastructure/pages/:
- ciudades.yaml: las 52 capitales de provincia más Mérida y Santiago (capitales de comunidad), con su
  comunidad, provincia, coordenadas de Wikidata (CC0), zona horaria y zonas de aviso EMMA_ID.
- provincias.geojson: las 52 provincias de Natural Earth (dominio público), simplificadas, con su comunidad.

Las zonas EMMA salen de plugins/meteoalarm/web/zonas_emma_es.json: cada zona va a la provincia que contiene
su punto interior. Sin red ni Wikidata no hace nada: la lista generada ya está en el repositorio.
"""

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "infrastructure" / "pages"
EMMA = ROOT / "plugins" / "meteoalarm" / "web" / "zonas_emma_es.json"

# Comunidad de cada provincia (ISO 3166-2) y nombre oficial de la comunidad. Natural Earth mezcla idiomas.
COMMUNITIES: dict[str, tuple[str, list[str]]] = {
    "andalucia": ("Andalucía", ["ES-AL", "ES-CA", "ES-CO", "ES-GR", "ES-H", "ES-J", "ES-MA", "ES-SE"]),
    "aragon": ("Aragón", ["ES-HU", "ES-TE", "ES-Z"]),
    "asturias": ("Principado de Asturias", ["ES-O"]),
    "baleares": ("Illes Balears", ["ES-PM"]),
    "canarias": ("Canarias", ["ES-GC", "ES-TF"]),
    "cantabria": ("Cantabria", ["ES-S"]),
    "castilla-la-mancha": ("Castilla-La Mancha", ["ES-AB", "ES-CR", "ES-CU", "ES-GU", "ES-TO"]),
    "castilla-y-leon": ("Castilla y León", ["ES-AV", "ES-BU", "ES-LE", "ES-P", "ES-SA", "ES-SG", "ES-SO",
                                            "ES-VA", "ES-ZA"]),
    "cataluna": ("Cataluña", ["ES-B", "ES-GI", "ES-L", "ES-T"]),
    "comunitat-valenciana": ("Comunitat Valenciana", ["ES-A", "ES-CS", "ES-V"]),
    "extremadura": ("Extremadura", ["ES-BA", "ES-CC"]),
    "galicia": ("Galicia", ["ES-C", "ES-LU", "ES-OR", "ES-PO"]),
    "madrid": ("Comunidad de Madrid", ["ES-M"]),
    "murcia": ("Región de Murcia", ["ES-MU"]),
    "navarra": ("Comunidad Foral de Navarra", ["ES-NA"]),
    "pais-vasco": ("País Vasco", ["ES-BI", "ES-SS", "ES-VI"]),
    "la-rioja": ("La Rioja", ["ES-LO"]),
    "ceuta": ("Ceuta", ["ES-CE"]),
    "melilla": ("Melilla", ["ES-ML"]),
}
# Nombre de la provincia y de su capital tal como se usan hoy (Wikidata devuelve a veces el antiguo)
PROVINCES: dict[str, tuple[str, str]] = {
    "ES-A": ("Alicante", "Alicante"), "ES-AB": ("Albacete", "Albacete"), "ES-AL": ("Almería", "Almería"),
    "ES-AV": ("Ávila", "Ávila"), "ES-B": ("Barcelona", "Barcelona"), "ES-BA": ("Badajoz", "Badajoz"),
    "ES-BI": ("Bizkaia", "Bilbao"), "ES-BU": ("Burgos", "Burgos"), "ES-C": ("A Coruña", "A Coruña"),
    "ES-CA": ("Cádiz", "Cádiz"), "ES-CC": ("Cáceres", "Cáceres"), "ES-CE": ("Ceuta", "Ceuta"),
    "ES-CO": ("Córdoba", "Córdoba"), "ES-CR": ("Ciudad Real", "Ciudad Real"),
    "ES-CS": ("Castellón", "Castelló de la Plana"), "ES-CU": ("Cuenca", "Cuenca"),
    "ES-GC": ("Las Palmas", "Las Palmas de Gran Canaria"), "ES-GI": ("Girona", "Girona"),
    "ES-GR": ("Granada", "Granada"), "ES-GU": ("Guadalajara", "Guadalajara"), "ES-H": ("Huelva", "Huelva"),
    "ES-HU": ("Huesca", "Huesca"), "ES-J": ("Jaén", "Jaén"), "ES-L": ("Lleida", "Lleida"),
    "ES-LE": ("León", "León"), "ES-LO": ("La Rioja", "Logroño"), "ES-LU": ("Lugo", "Lugo"),
    "ES-M": ("Madrid", "Madrid"), "ES-MA": ("Málaga", "Málaga"), "ES-ML": ("Melilla", "Melilla"),
    "ES-MU": ("Murcia", "Murcia"), "ES-NA": ("Navarra", "Pamplona"), "ES-O": ("Asturias", "Oviedo"),
    "ES-OR": ("Ourense", "Ourense"), "ES-P": ("Palencia", "Palencia"), "ES-PM": ("Illes Balears", "Palma"),
    "ES-PO": ("Pontevedra", "Pontevedra"), "ES-S": ("Cantabria", "Santander"), "ES-SA": ("Salamanca", "Salamanca"),
    "ES-SE": ("Sevilla", "Sevilla"), "ES-SG": ("Segovia", "Segovia"), "ES-SO": ("Soria", "Soria"),
    "ES-SS": ("Gipuzkoa", "Donostia / San Sebastián"), "ES-T": ("Tarragona", "Tarragona"),
    "ES-TE": ("Teruel", "Teruel"), "ES-TF": ("Santa Cruz de Tenerife", "Santa Cruz de Tenerife"),
    "ES-TO": ("Toledo", "Toledo"), "ES-V": ("Valencia", "València"), "ES-VA": ("Valladolid", "Valladolid"),
    "ES-VI": ("Álava", "Vitoria-Gasteiz"), "ES-Z": ("Zaragoza", "Zaragoza"), "ES-ZA": ("Zamora", "Zamora"),
}
# Capitales de comunidad que no son capital de provincia: (código de la comunidad en Wikidata, provincia, nombre)
EXTRA_CAPITALS = [("ES-EX", "ES-BA", "Mérida"), ("ES-GA", "ES-C", "Santiago de Compostela")]
REGION_CAPITAL = {"andalucia": "ES-SE", "aragon": "ES-Z", "asturias": "ES-O", "baleares": "ES-PM",
                  "canarias": "ES-GC", "cantabria": "ES-S", "castilla-la-mancha": "ES-TO",
                  "castilla-y-leon": "ES-VA", "cataluna": "ES-B", "comunitat-valenciana": "ES-V",
                  "extremadura": "ES-EX", "galicia": "ES-GA", "madrid": "ES-M", "murcia": "ES-MU",
                  "navarra": "ES-NA", "pais-vasco": "ES-VI", "la-rioja": "ES-LO", "ceuta": "ES-CE",
                  "melilla": "ES-ML"}
# Provincias uniprovinciales que Wikidata solo guarda con el código de la comunidad
WIKIDATA_ALIAS = {"ES-LO": "ES-RI", "ES-MU": "ES-MC", "ES-NA": "ES-NC"}
SPARQL = ('SELECT ?iso ?coord WHERE { ?prov wdt:P300 ?iso . FILTER(STRSTARTS(?iso, "ES-")) '
          '?prov wdt:P36 ?cap . ?cap wdt:P625 ?coord . }')


def slugify(text: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return "-".join("".join(c if c.isalnum() else " " for c in t).split())


def wikidata_coords(user_agent: str) -> dict[str, tuple[float, float]]:
    """{código ISO: (lat, lon)} de la capital de cada provincia o comunidad (el primero si hay varios)."""
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": SPARQL})
    req = urllib.request.Request(url, headers={"Accept": "application/sparql-results+json", "User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=60) as resp:
        rows = json.load(resp)["results"]["bindings"]
    out: dict[str, tuple[float, float]] = {}
    for b in sorted(rows, key=lambda b: (b["iso"]["value"], b["coord"]["value"])):
        lon, lat = b["coord"]["value"].removeprefix("Point(").removesuffix(")").split()
        out.setdefault(b["iso"]["value"], (round(float(lat), 5), round(float(lon), 5)))
    for iso, alias in WIKIDATA_ALIAS.items():
        if iso not in out and alias in out:
            out[iso] = out[alias]
    return out


# ---------------------------------------------------------------- geometría (sin dependencias)
def _rdp(points: list, eps: float) -> list:
    """Ramer-Douglas-Peucker iterativo."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5
        best, idx = 0.0, -1
        for i in range(a + 1, b):
            x0, y0 = points[i]
            # Anillo cerrado (primer punto = último): la distancia es al punto, no a una recta de longitud cero
            d = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / norm if norm else ((x0 - x1) ** 2 + (y0 - y1) ** 2) ** 0.5
            if d > best:
                best, idx = d, i
        if best > eps and idx > 0:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def simplify(geometry: dict, eps: float = 0.01) -> dict:
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    out = []
    for poly in polys:
        rings = []
        for ring in poly:
            r = [[round(x, 3), round(y, 3)] for x, y in _rdp(ring, eps)]
            if len(r) >= 4:
                rings.append(r)
        if rings:
            out.append(rings)
    return {"type": "MultiPolygon", "coordinates": out}


def point_in_ring(x: float, y: float, ring: list) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def point_in_geometry(x: float, y: float, geometry: dict) -> bool:
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    return any(point_in_ring(x, y, p[0]) and not any(point_in_ring(x, y, h) for h in p[1:]) for p in polys)


def interior_point(geometry: dict) -> tuple[float, float]:
    """Un punto del anillo exterior más grande desplazado hacia dentro (centroide si cae dentro)."""
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    ring = max((p[0] for p in polys), key=len)
    cx = sum(p[0] for p in ring) / len(ring)
    cy = sum(p[1] for p in ring) / len(ring)
    if point_in_ring(cx, cy, ring):
        return cx, cy
    for p in ring:      # punto medio entre el centroide y cada vértice hasta dar con uno interior
        mx, my = (cx + p[0]) / 2, (cy + p[1]) / 2
        if point_in_ring(mx, my, ring):
            return mx, my
    return ring[0][0], ring[0][1]


def build(natural_earth: Path, coords: dict[str, tuple[float, float]]) -> tuple[dict, dict]:
    ne = json.loads(natural_earth.read_text(encoding="utf-8"))
    provinces = {f["properties"]["iso_3166_2"]: f for f in ne["features"] if f["properties"].get("adm0_a3") == "ESP"}
    missing = set(PROVINCES) - set(provinces)
    if missing:
        raise SystemExit(f"Natural Earth no trae: {sorted(missing)}")
    community_of = {iso: slug for slug, (_, isos) in COMMUNITIES.items() for iso in isos}

    emma_by_province: dict[str, list[str]] = {iso: [] for iso in PROVINCES}
    for z in json.loads(EMMA.read_text(encoding="utf-8"))["features"]:
        x, y = interior_point(z["geometry"])
        iso = next((i for i, f in provinces.items() if i in PROVINCES and point_in_geometry(x, y, f["geometry"])), None)
        if iso is None:     # zona costera cuyo punto cae en el mar: la provincia con el centroide más cercano
            iso = min(PROVINCES, key=lambda i: sum((a - b) ** 2 for a, b in
                                                   zip(interior_point(provinces[i]["geometry"]), (x, y), strict=True)))
        emma_by_province[iso].append(z["properties"]["code"])

    cities = []
    for iso, (province, name) in sorted(PROVINCES.items(), key=lambda kv: (community_of[kv[0]], kv[1][1])):
        lat, lon = coords[iso]
        cities.append({"slug": slugify(name), "name": name, "province": province, "province_iso": iso,
                       "community": community_of[iso], "lat": lat, "lon": lon,
                       "timezone": "Atlantic/Canary" if iso in ("ES-GC", "ES-TF") else
                       ("Africa/Ceuta" if iso in ("ES-CE", "ES-ML") else "Europe/Madrid"),
                       "emma": sorted(emma_by_province[iso])})
    for region_iso, province_iso, name in EXTRA_CAPITALS:
        lat, lon = coords[region_iso]
        cities.append({"slug": slugify(name), "name": name, "province": PROVINCES[province_iso][0],
                       "province_iso": province_iso, "community": community_of[province_iso], "lat": lat, "lon": lon,
                       "timezone": "Europe/Madrid", "emma": sorted(emma_by_province[province_iso])})
    cities.sort(key=lambda c: (c["community"], c["slug"]))
    capital_slug = {}
    for slug, iso in REGION_CAPITAL.items():
        target = next(n for r, _, n in EXTRA_CAPITALS if r == iso) if iso in ("ES-EX", "ES-GA") else PROVINCES[iso][1]
        capital_slug[slug] = slugify(target)
    communities = [{"slug": slug, "name": name, "capital": capital_slug[slug],
                    "provinces": sorted(isos)} for slug, (name, isos) in sorted(COMMUNITIES.items())]
    doc = {"generated_by": "tools/pages_cities.py",
           "sources": {"coordinates": "Wikidata (CC0)", "polygons": "Natural Earth 10m admin-1 v5.1.2 (dominio público)",
                       "warning_zones": "plugins/meteoalarm/web/zonas_emma_es.json"},
           "communities": communities, "cities": cities}
    geo = {"type": "FeatureCollection", "name": "provincias_es",
           "source": "Natural Earth 10m admin-1 v5.1.2, simplificado (tolerancia 0,01°)", "license": "Dominio público",
           "features": [{"type": "Feature", "properties": {"iso": iso, "name": PROVINCES[iso][0],
                                                           "community": community_of[iso]},
                         "geometry": simplify(provinces[iso]["geometry"])} for iso in sorted(PROVINCES)]}
    return doc, geo


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--natural-earth", type=Path, required=True)
    ap.add_argument("--user-agent", default="Otea/pages_cities (proyecto libre; +https://github.com/)")
    args = ap.parse_args(argv)
    doc, geo = build(args.natural_earth, wikidata_coords(args.user_agent))
    OUT.mkdir(parents=True, exist_ok=True)
    header = "# Generado con tools/pages_cities.py: no editar a mano (salvo correcciones que se pasen al script).\n"
    (OUT / "ciudades.yaml").write_text(header + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=120),
                                       encoding="utf-8", newline="\n")
    (OUT / "provincias.geojson").write_text(json.dumps(geo, ensure_ascii=False, separators=(",", ":")),
                                            encoding="utf-8", newline="\n")
    print(f"{len(doc['cities'])} ciudades, {len(doc['communities'])} comunidades, "
          f"{sum(len(c['emma']) for c in doc['cities'] if c['slug'] not in ('merida', 'santiago-de-compostela'))} zonas EMMA")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Genera plugins/europa_plus/catalogo/ciudades.json desde Natural Earth «populated places simple» (dominio público).

Uso: python -I tools/plus_ciudades.py <ne_10m_populated_places_simple.zip>

Descarga: https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_populated_places_simple.zip (verificada el
2026-10-29). Se lee solo el .dbf (los atributos), con un lector propio: no hace falta ninguna librería.

Criterio (información limitada, no profunda): capitales y núcleos grandes, no solo las ciudades principales.
- Europa: capitales y núcleos de 100 000 habitantes o más (área metropolitana).
- Resto del mundo: capitales y núcleos de 500 000 o más.
El catálogo lleva todos; el addon filtra por población en ejecución (ajustes `min_pop_europa` y `min_pop_mundo`),
así que subir o bajar el umbral no pide regenerar nada mientras quede dentro de estos mínimos.
"""

import json
import struct
import sys
import unicodedata
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "plugins" / "europa_plus" / "catalogo" / "ciudades.json"
EUROPE = {
    "AL", "AD", "AT", "BY", "BE", "BA", "BG", "HR", "CY", "CZ", "DK", "EE", "FO", "FI", "FR", "DE", "GI", "GR", "HU",
    "IS", "IE", "IT", "XK", "LV", "LI", "LT", "LU", "MT", "MD", "MC", "ME", "NL", "MK", "NO", "PL", "PT", "RO", "RU",
    "SM", "RS", "SK", "SI", "ES", "SE", "CH", "UA", "GB", "VA", "TR",
}
# Rusia y Turquía cruzan Europa y Asia: solo cuentan las ciudades al oeste de estas longitudes
EUROPE_MAX_LON = {"RU": 60.0, "TR": 30.0}
MIN_POP_EUROPE, MIN_POP_WORLD = 100_000, 500_000


def read_dbf(data: bytes):
    count, header_len, record_len = struct.unpack("<IHH", data[4:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, data[pos + 16]))
        pos += 32
    for i in range(count):
        rec = data[header_len + i * record_len: header_len + (i + 1) * record_len]
        if rec[:1] == b"*":                         # borrado
            continue
        out, off = {}, 1
        for name, length in fields:
            out[name] = rec[off:off + length].decode("utf-8", "replace").strip()
            off += length
        yield out


# Marcas invisibles de dirección de texto que trae Natural Earth en algunos nombres («Granada» + U+200E): rompen el
# dibujo de etiquetas de Cesium (RangeError al renderizar). Se quitan de todo texto del catálogo.
INVISIBLE = dict.fromkeys(list(range(0x200B, 0x2010)) + list(range(0x202A, 0x202F)) + list(range(0x2060, 0x2070)) + [0xFEFF])


def clean(text: str) -> str:
    return text.translate(INVISIBLE).strip()


def slug(text: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(c if c.isalnum() else "-" for c in ascii_.lower()).strip("-")


def main(zip_path: str) -> None:
    with zipfile.ZipFile(zip_path) as z:
        dbf = z.read("ne_10m_populated_places_simple.dbf")
    cities, seen = [], set()
    for r in read_dbf(dbf):
        iso = r["iso_a2"]
        if iso in ("-99", ""):
            continue
        lat, lon, pop = float(r["latitude"]), float(r["longitude"]), int(float(r["pop_max"] or 0))
        capital = r["adm0cap"] == "1"
        europe = iso in EUROPE and lon <= EUROPE_MAX_LON.get(iso, 180.0)
        if not (capital or pop >= (MIN_POP_EUROPE if europe else MIN_POP_WORLD)):
            continue
        if iso in EUROPE_MAX_LON and not europe and not capital:
            continue
        r = {k: clean(v) for k, v in r.items()}
        key = f"{iso.lower()}-{slug(r['nameascii'] or r['name'])}"
        if key in seen:
            continue
        seen.add(key)
        cities.append({"id": key, "name": r["name"], "country": r["adm0name"], "iso2": iso, "lat": round(lat, 3),
                       "lon": round(lon, 3), "pop": pop, "capital": capital, "region": "europa" if europe else "mundo"})
    cities.sort(key=lambda c: (c["region"] != "europa", c["country"], -c["pop"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"source": "Natural Earth populated places (dominio público)",
                               "min_pop": {"europa": MIN_POP_EUROPE, "mundo": MIN_POP_WORLD}, "cities": cities},
                              ensure_ascii=False, indent=0) + "\n", encoding="utf-8", newline="\n")
    eu = sum(c["region"] == "europa" for c in cities)
    print(f"{len(cities)} ciudades ({eu} en Europa, {len(cities) - eu} en el resto) -> {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])

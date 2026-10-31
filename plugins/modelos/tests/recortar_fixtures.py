"""Regenera las fixtures de `modelos` a partir de ficheros reales (necesita red y eccodes).

Uso: python plugins/modelos/tests/recortar_fixtures.py 2026102700

Descarga el paso +6 h de la pasada indicada de ICON-EU (DWD) y de ECMWF IFS, y recorta cada mensaje GRIB a una
zona pequeña con eccodes, conservando cabeceras, valores originales y empaquetado. Así la fixture es un recorte de
datos reales que cabe en el repositorio. El índice de ECMWF se reescribe con los desplazamientos del recorte.
"""

import bz2
import json
import sys
import urllib.request
from pathlib import Path

import eccodes
import numpy as np

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
UA = {"User-Agent": "Otea fixtures (+https://github.com/)"}
ICON_FIELDS = ["t_2m", "tot_prec", "u_10m", "v_10m", "clct", "pmsl", "vmax_10m", "cape_ml", "hzerocl", "snowlmt"]
ECMWF_PARAMS = ["2t", "tp", "10u", "10v", "tcc", "msl", "10fg"]
ICON_BOX = (-4.75, 39.5, -2.75, 41.5)          # oeste, sur, este, norte: centro peninsular
ECMWF_BOX = (-18.25, 27.5, -13.25, 29.5)       # Canarias


def get(url: str, rng: tuple[int, int] | None = None) -> bytes:
    headers = dict(UA)
    if rng:
        headers["Range"] = f"bytes={rng[0]}-{rng[0] + rng[1] - 1}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as r:
        return r.read()


def crop_message(message: bytes, box: tuple[float, float, float, float]) -> bytes:
    h = eccodes.codes_new_from_message(message)
    try:
        ni, nj = eccodes.codes_get(h, "Ni"), eccodes.codes_get(h, "Nj")
        lat0 = eccodes.codes_get(h, "latitudeOfFirstGridPointInDegrees")
        lon0 = eccodes.codes_get(h, "longitudeOfFirstGridPointInDegrees")
        dx = eccodes.codes_get(h, "iDirectionIncrementInDegrees")
        dy = eccodes.codes_get(h, "jDirectionIncrementInDegrees")
        jpos = eccodes.codes_get(h, "jScansPositively") == 1
        values = eccodes.codes_get_values(h).reshape(nj, ni)
        lats = lat0 + (dy if jpos else -dy) * np.arange(nj)
        lons = (lon0 + dx * np.arange(ni) + 180.0) % 360.0 - 180.0
        west, south, east, north = box
        rows = np.where((lats >= south) & (lats <= north))[0]
        cols = np.where((lons >= west) & (lons <= east))[0]
        sub = values[np.ix_(rows, cols)]
        c = eccodes.codes_clone(h)
        try:
            eccodes.codes_set(c, "Ni", len(cols))
            eccodes.codes_set(c, "Nj", len(rows))
            eccodes.codes_set(c, "latitudeOfFirstGridPointInDegrees", float(lats[rows[0]]))
            eccodes.codes_set(c, "latitudeOfLastGridPointInDegrees", float(lats[rows[-1]]))
            eccodes.codes_set(c, "longitudeOfFirstGridPointInDegrees", float(lons[cols[0]]) % 360.0)
            eccodes.codes_set(c, "longitudeOfLastGridPointInDegrees", float(lons[cols[-1]]) % 360.0)
            eccodes.codes_set_values(c, sub.ravel())
            return eccodes.codes_get_message(c)
        finally:
            eccodes.codes_release(c)
    finally:
        eccodes.codes_release(h)


def main(run: str) -> None:
    day, hour = run[:8], run[8:10]
    icon = b""
    for field in ICON_FIELDS:
        url = (f"https://opendata.dwd.de/weather/nwp/icon-eu/grib/{hour}/{field}/"
               f"icon-eu_europe_regular-lat-lon_single-level_{run}_006_{field.upper()}.grib2.bz2")
        icon += crop_message(bz2.decompress(get(url)), ICON_BOX)
    (FIXTURES / f"icon-eu_{run}_006_recorte.grib2.bz2").write_bytes(bz2.compress(icon))

    base = f"https://data.ecmwf.int/forecasts/{day}/{hour}z/ifs/0p25/oper/{day}{hour}0000-6h-oper-fc"
    lines = [json.loads(x) for x in get(base + ".index").decode().splitlines() if x.strip()]
    grib, index = b"", []
    for param in ECMWF_PARAMS:
        entry = next(e for e in lines if e["param"] == param and e["levtype"] == "sfc" and "levelist" not in e)
        part = crop_message(get(base + ".grib2", (entry["_offset"], entry["_length"])), ECMWF_BOX)
        index.append({**entry, "_offset": len(grib), "_length": len(part)})
        grib += part
    stem = f"ecmwf-ifs_{day}{hour}0000-6h_recorte"
    (FIXTURES / f"{stem}.grib2").write_bytes(grib)
    (FIXTURES / f"{stem}.index").write_text("".join(json.dumps(e) + "\n" for e in index), encoding="utf-8",
                                            newline="\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2026102700")

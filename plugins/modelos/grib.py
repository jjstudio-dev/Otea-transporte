"""Lectura de GRIB2 con eccodes (dependencia opcional; sin ella el addon queda en `needs_dependency`).

ICON-EU y ECMWF empaquetan con CCSDS (plantilla 5.42), que solo se descomprime con libaec: por eso no basta con
leer los bytes a mano. La función es pura salvo la llamada a eccodes y bloquea: llamarla en un hilo.
"""

import bz2
import threading
from dataclasses import dataclass
from functools import partial

import numpy as np

from .normalize import axes

# eccodes no es seguro entre hilos: dos decodificaciones a la vez (ICON-EU y ECMWF al arrancar) fallan con «no
# definitions found» y pueden tirar el proceso. Cada mensaje tarda milisegundos, así que basta con serializarlas.
_LOCK = threading.Lock()


@dataclass(frozen=True)
class Field:
    short_name: str
    units: str
    values: np.ndarray          # (Nj, Ni) en el orden de la malla
    lats: np.ndarray
    lons: np.ndarray
    missing: float | None


def messages(content: bytes) -> list[Field]:
    """Todos los mensajes GRIB2 de una respuesta (comprimida con bzip2 o no)."""
    import eccodes  # dependencia opcional (python_extras)

    if content[:3] == b"BZh":
        content = bz2.decompress(content)
    with _LOCK:
        return _decode(eccodes, content)


def _decode(eccodes, content: bytes) -> list[Field]:
    out, pos = [], 0
    while (start := content.find(b"GRIB", pos)) >= 0:
        h = eccodes.codes_new_from_message(content[start:])
        try:
            g = partial(eccodes.codes_get, h)
            ni, nj = g("Ni"), g("Nj")
            lats, lons = axes(g("latitudeOfFirstGridPointInDegrees"), g("longitudeOfFirstGridPointInDegrees"),
                              g("iDirectionIncrementInDegrees"), g("jDirectionIncrementInDegrees"), ni, nj,
                              g("jScansPositively") == 1)
            missing = g("missingValue") if g("bitmapPresent") else None
            out.append(Field(g("shortName"), g("units"), eccodes.codes_get_values(h).reshape(nj, ni), lats, lons,
                             missing))
            pos = start + g("totalLength")
        finally:
            eccodes.codes_release(h)
    return out


def pick(fields: list[Field], short_name: str) -> Field:
    """El mensaje con ese nombre; ValueError si la respuesta no lo trae."""
    for f in fields:
        if f.short_name == short_name:
            return f
    raise ValueError(f"la respuesta no trae {short_name} (trae {[f.short_name for f in fields]})")

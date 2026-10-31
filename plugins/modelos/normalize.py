"""Normalización pura de mallas (sin E/S): recorte, unidades, variables derivadas y codificación compacta.

Una malla se guarda de norte a sur y de oeste a este, con `bbox` = [oeste, sur, este, norte] de los centros de
celda. Los valores van cuantizados a uint16 (little-endian, en base64): `valor = offset + q * scale`, y 65535
significa dato desconocido. Con 65.534 niveles, el error de cuantización es despreciable frente al del modelo.
"""

import base64
from dataclasses import dataclass

import numpy as np

NULL_Q = 65535
LEVELS = 65534


@dataclass(frozen=True)
class Grid:
    """Malla recortada: `values[fila, columna]`, fila 0 al norte."""
    values: np.ndarray
    west: float
    south: float
    east: float
    north: float
    dx: float
    dy: float

    @property
    def nx(self) -> int:
        return int(self.values.shape[1])

    @property
    def ny(self) -> int:
        return int(self.values.shape[0])

    @property
    def bbox(self) -> list[float]:
        return [self.west, self.south, self.east, self.north]


def axes(first_lat: float, first_lon: float, dx: float, dy: float, ni: int, nj: int,
         j_positive: bool) -> tuple[np.ndarray, np.ndarray]:
    """Latitudes y longitudes de una malla regular GRIB; longitudes en [-180, 180)."""
    lats = first_lat + (dy if j_positive else -dy) * np.arange(nj)
    lons = (first_lon + dx * np.arange(ni) + 180.0) % 360.0 - 180.0
    return np.round(lats, 6), np.round(lons, 6)


def crop(values: np.ndarray, lats: np.ndarray, lons: np.ndarray, bbox: list[float]) -> Grid:
    """Recorta una malla regular a `bbox` (oeste, sur, este, norte) y la ordena de norte a sur y oeste a este.

    `values` tiene forma (len(lats), len(lons)). Si el recorte sale vacío (fuera del dominio), ValueError."""
    west, south, east, north = bbox
    rows = np.where((lats >= south - 1e-9) & (lats <= north + 1e-9))[0]
    cols = np.where((lons >= west - 1e-9) & (lons <= east + 1e-9))[0]
    if rows.size < 2 or cols.size < 2:
        raise ValueError(f"el recorte {bbox} queda fuera de la malla")
    rows = rows[np.argsort(-lats[rows])]          # norte → sur
    cols = cols[np.argsort(lons[cols])]           # oeste → este
    sub = np.asarray(values, dtype=np.float64)[np.ix_(rows, cols)]
    sel_lats, sel_lons = lats[rows], lons[cols]
    return Grid(sub, float(sel_lons[0]), float(sel_lats[-1]), float(sel_lons[-1]), float(sel_lats[0]),
                float(abs(sel_lons[1] - sel_lons[0])), float(abs(sel_lats[0] - sel_lats[1])))


def with_values(grid: Grid, values: np.ndarray) -> Grid:
    return Grid(values, grid.west, grid.south, grid.east, grid.north, grid.dx, grid.dy)


def convert(values: np.ndarray, factor: float = 1.0, offset: float = 0.0, missing: float | None = None) -> np.ndarray:
    """Unidad de la fuente → unidad canónica: `v * factor + offset`. `missing` (p. ej. 9999 en GRIB) → NaN."""
    out = np.asarray(values, dtype=np.float64)
    if missing is not None:
        out = np.where(out == missing, np.nan, out)
    return out * factor + offset


def wind_speed(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    return np.hypot(u, v)


def precipitation_rate(accum_now: np.ndarray, accum_prev: np.ndarray | None, hours: float) -> np.ndarray:
    """Lluvia media (mm/h) entre dos pasos de una precipitación acumulada desde el inicio de la pasada.

    En el paso 0 (sin anterior) es 0. Las diferencias negativas (redondeo de la fuente) cuentan como 0."""
    if accum_prev is None or hours <= 0:
        return np.zeros_like(np.asarray(accum_now, dtype=np.float64))
    return np.clip((np.asarray(accum_now) - np.asarray(accum_prev)) / hours, 0.0, None)


def encode(values: np.ndarray) -> dict:
    """Valores → {encoding, offset, scale, min, max, data}; NaN se codifica como 65535 (desconocido)."""
    arr = np.asarray(values, dtype=np.float64)
    finite = np.isfinite(arr)
    if not finite.any():
        q = np.full(arr.shape, NULL_Q, dtype="<u2")
        return {"encoding": "u16le-b64", "offset": 0.0, "scale": 0.0, "min": None, "max": None,
                "data": base64.b64encode(q.tobytes()).decode("ascii")}
    lo, hi = float(arr[finite].min()), float(arr[finite].max())
    scale = (hi - lo) / LEVELS if hi > lo else 0.0
    q = np.full(arr.shape, NULL_Q, dtype="<u2")
    q[finite] = np.rint((arr[finite] - lo) / scale).astype("<u2") if scale else 0
    return {"encoding": "u16le-b64", "offset": lo, "scale": scale, "min": round(lo, 4), "max": round(hi, 4),
            "data": base64.b64encode(q.tobytes()).decode("ascii")}


def decode(payload: dict, nx: int, ny: int) -> np.ndarray:
    """Inversa de `encode` (la usan los tests y quien quiera leer la malla en Python)."""
    q = np.frombuffer(base64.b64decode(payload["data"]), dtype="<u2").reshape(ny, nx)
    out = payload["offset"] + q.astype(np.float64) * payload["scale"]
    return np.where(q == NULL_Q, np.nan, out)


def difference(current: dict, previous: dict, nx: int, ny: int) -> dict:
    """Malla codificada de `current - previous` (misma malla); desconocido si falta cualquiera de los dos."""
    if (current.get("nx"), current.get("ny"), current.get("bbox")) != (previous.get("nx"), previous.get("ny"),
                                                                       previous.get("bbox")):
        raise ValueError("las dos mallas no coinciden")
    return encode(decode(current, nx, ny) - decode(previous, nx, ny))


def value_at(grid: Grid, lat: float, lon: float) -> float | None:
    """Valor bilineal en un punto, o None fuera de la malla o si falta alguna esquina."""
    if not (grid.south <= lat <= grid.north and grid.west <= lon <= grid.east):
        return None
    fx = (lon - grid.west) / grid.dx
    fy = (grid.north - lat) / grid.dy
    x0, y0 = min(int(fx), grid.nx - 2), min(int(fy), grid.ny - 2)
    tx, ty = fx - x0, fy - y0
    c = grid.values[y0:y0 + 2, x0:x0 + 2]
    if not np.isfinite(c).all():
        return None
    top = c[0, 0] * (1 - tx) + c[0, 1] * tx
    bottom = c[1, 0] * (1 - tx) + c[1, 1] * tx
    return float(top * (1 - ty) + bottom * ty)

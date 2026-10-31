"""Formatos de exportación en streaming. Funciones puras sobre iterables de filas."""

import csv
import io
import json
from collections.abc import AsyncIterator, Iterable

MEDIA = {"csv": "text/csv; charset=utf-8", "json": "application/x-ndjson",
         "geojson": "application/geo+json"}


def _csv_line(values: Iterable) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow(["" if v is None else v for v in values])
    return buf.getvalue()


async def as_csv(columns: list[str], rows: AsyncIterator[dict]) -> AsyncIterator[bytes]:
    yield _csv_line(columns).encode("utf-8")
    async for row in rows:
        yield _csv_line(row.get(c) for c in columns).encode("utf-8")


async def as_ndjson(rows: AsyncIterator[dict]) -> AsyncIterator[bytes]:
    """Un objeto JSON por línea: se puede leer en streaming sin cargar todo en memoria."""
    async for row in rows:
        yield (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


async def as_geojson(rows: AsyncIterator[dict], attribution: list[str]) -> AsyncIterator[bytes]:
    """FeatureCollection de eventos, emitida feature a feature."""
    head = {"type": "FeatureCollection", "attribution": attribution}
    yield (json.dumps(head, ensure_ascii=False)[:-1] + ', "features": [').encode("utf-8")
    first = True
    async for e in rows:
        geom = e.get("geometry") or ({"type": "Point", "coordinates": [e["lon"], e["lat"]]}
                                     if e.get("lat") is not None and e.get("lon") is not None else None)
        props = {k: v for k, v in e.items() if k not in ("geometry", "lat", "lon")}
        feature = {"type": "Feature", "id": f"{e['source']}:{e['external_id']}", "geometry": geom,
                   "properties": props}
        yield (("" if first else ",") + json.dumps(feature, ensure_ascii=False)).encode("utf-8")
        first = False
    yield b"]}"

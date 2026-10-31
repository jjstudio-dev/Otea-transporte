"""Embalses: la reserva de agua de todos los embalses de España, semana a semana desde 1988.

Fuente: boletín hidrológico del MITECO, `BD-Embalses.zip` (verificada el 21-10-2026): una base Access de 222 MB
(10 MB comprimida) que se publica cada semana con los datos del martes. Se descarga solo si ha cambiado
(`Last-Modified`) y se lee con `access-parser` (dependencia opcional; sin ella, el addon queda en
`needs_dependency`). Leerla tarda unos 40 s: va en un hilo aparte para no frenar el servidor.

Se guarda la serie semanal de cada cuenca y del total (`series_points`, % y hm³) y una foto del último boletín
con cada embalse frente a la semana anterior, al mismo boletín del año pasado y a la media de 10 años. La base no
trae coordenadas: el addon trabaja por cuencas, no por distancia.
"""

import asyncio
import io
import json
import tempfile
import zipfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query

from dash_core.sdk import (
    ApiError,
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SeriesPoint,
    SourceUnavailable,
    envelope,
    iso,
    utcnow,
)

from .normalize import rows_from_table, series_points, summary

SOURCE = "embalses"
PRODUCT = "boletin"
URL = ("https://www.miteco.gob.es/content/dam/miteco/es/agua/temas/evaluacion-de-los-recursos-hidricos/"
       "boletin-hidrologico/Historico-de-embalses/BD-Embalses.zip")
TABLE = "T_Datos Embalses 1988-2026"
STATE_KEY = "embalses:last_modified"
SNAPSHOT_TTL_S = 15 * 86400
NOTICE = LicenseNotice(source=SOURCE, license="Reutilización de información del sector público (Ley 37/2007)",
                       text="Boletín hidrológico · Ministerio para la Transición Ecológica (MITECO)",
                       url="https://www.miteco.gob.es/es/agua/temas/evaluacion-de-los-recursos-hidricos/"
                           "boletin-hidrologico.html")


def read_mdb_table(content: bytes) -> dict[str, list]:
    """Zip del MITECO → tabla de la base Access (columnas → listas). Bloquea ~40 s: llamar en un hilo.

    También acepta un zip con un .json de las mismas columnas (el recorte del modo replay y de los tests)."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        jsons = [n for n in z.namelist() if n.lower().endswith(".json")]
        if jsons:
            return json.loads(z.read(jsons[0]).decode("utf-8"))
        from access_parser import AccessParser  # dependencia opcional (python_extras)
        name = next(n for n in z.namelist() if n.lower().endswith(".mdb"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(z.extract(name, tmp))
            parser = AccessParser(str(path))
            table = next((t for t in parser.catalog if t.startswith("T_Datos Embalses")), TABLE)
            return parser.parse_table(table)


class EmbalsesPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("boletin", self.ingest, "20 7 * * 3", run_on_start=True)   # el boletín sale los martes
        router = APIRouter()

        @router.get("/resumen", summary="Reserva del último boletín: España, cuencas y embalses")
        async def resume(ambito: Annotated[str | None, Query(max_length=80)] = None):
            snap = await ctx.store.get_snapshot(SOURCE, "summary", allow_expired=True)
            if not snap:
                return envelope({"status": "pending"}, sources=[SOURCE], license_notices=[NOTICE])
            data = snap["data"]
            if ambito:
                data = {**data, "reservoirs": [r for r in data["reservoirs"] if r["ambito_slug"] == ambito]}
            return envelope({"status": "ok", **data}, sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        @router.get("/serie/{key}", summary="Historia semanal (% lleno) de una cuenca o de España")
        async def series(key: str, years: Annotated[int, Query(ge=1, le=40)] = 5):
            start = iso(utcnow().replace(year=utcnow().year - years))
            rows = await ctx.store.scalar_series(f"embalses.{key}.pct", start=start)
            if not rows:
                raise ApiError(404, "NOT_FOUND", f"Sin serie para {key}")
            return envelope({"key": key, "points": [[r["t"], r["v"]] for r in rows]}, sources=[SOURCE],
                            license_notices=[NOTICE])

        ctx.add_router(router)

    async def ingest(self, force: bool = False) -> None:
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            head = await self.ctx.http.request("HEAD", URL)
            run.calls += 1
            stamp = head.headers.get("last-modified") or head.headers.get("etag")
            have = await self.ctx.store.get_snapshot(SOURCE, "summary")
            if not force and have and stamp and stamp == await self.ctx.store.kv_get(STATE_KEY):
                return                                     # mismo boletín: nada que hacer
            resp = await self.ctx.http.get(URL)
            run.calls += 1
            if resp.status_code != 200:
                raise SourceUnavailable(SOURCE, f"HTTP {resp.status_code}")
            table = await asyncio.to_thread(read_mdb_table, resp.content)
            run.add(await self.store_table(table))
            if stamp:
                await self.ctx.store.kv_set(STATE_KEY, stamp)

    async def store_table(self, table: dict[str, list]) -> IngestResult:
        """Tabla ya leída → serie semanal por cuenca y foto del último boletín."""
        rows = rows_from_table(table)
        points = []
        for key, day, pct, hm3 in series_points(rows):
            at = f"{day}T00:00:00Z"
            points.append(SeriesPoint(SOURCE, f"embalses.{key}.pct", at, pct, unit="%"))
            points.append(SeriesPoint(SOURCE, f"embalses.{key}.hm3", at, hm3, unit="hm3"))
        result = await self.ctx.store.upsert_series(points)
        await self.ctx.store.put_snapshot(SOURCE, "summary", summary(rows), SNAPSHOT_TTL_S)
        return result


def create_plugin() -> Plugin:
    return EmbalsesPlugin()

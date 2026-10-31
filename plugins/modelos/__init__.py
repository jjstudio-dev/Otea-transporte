"""Modelos: predicción en malla de ICON-EU (DWD) y ECMWF IFS para pintarla en el mapa (GRID-001).

Por cada pasada nueva descarga solo los campos y pasos necesarios, recorta España, pasa a las unidades de Otea y
guarda cada variable y paso como JSON compacto (uint16 en base64, ver normalize.py) en `<data_dir>/modelos/`.
ICON-EU (~7 km) cubre la Península y Baleares; Canarias sale de ECMWF (~25 km), que además sirve de respaldo.
Las dos fuentes son CC BY 4.0, sin key ni cuota declarada; aun así se descarga con poca concurrencia.

Leer GRIB2 necesita eccodes (dependencia opcional; sin ella, `needs_dependency`).
"""

import asyncio
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter
from fastapi import Path as PathParam

from dash_core.sdk import (
    ApiError,
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    parse_iso,
    utcnow,
)

from . import grib
from .fuentes import MODELOS, VARIABLES, Modelo, ciclo_id, ecmwf_rangos, ecmwf_url, icon_url
from .normalize import convert, crop, difference, encode, precipitation_rate, wind_speed, with_values

SOURCE = "modelos"
KEEP = 2                     # pasadas guardadas por modelo (la actual y la anterior, mientras se escribe otra)
CONCURRENCY = 4
CATALOG_TTL_S = 3 * 86400
NOTICES = {m.id: LicenseNotice(source=SOURCE, license="CC BY 4.0", text=m.atribucion, url=m.licencia_url)
           for m in MODELOS.values()}
ENABLED = {"icon-eu": "icon_eu", "ecmwf-ifs": "ecmwf", "ecmwf-aifs": "aifs"}


def build_step(model: Modelo, fields: dict[str, grib.Field], prev_acc, hours: float):
    """Campos decodificados de un paso → ({variable: Grid}, precipitación acumulada para el paso siguiente)."""
    grids, acc = {}, None
    for campo in model.campos:
        f = fields[campo.clave]
        g = crop(f.values, f.lats, f.lons, list(model.bbox))
        g = with_values(g, convert(g.values, campo.factor, campo.offset, f.missing))
        if campo.rol == "precipitation_acc":
            acc = g
        else:
            grids[campo.rol] = g
    if acc is not None:
        grids["precipitation"] = with_values(acc, precipitation_rate(
            acc.values, prev_acc.values if prev_acc is not None else None, hours))
    if "wind_u_10m" in grids and "wind_v_10m" in grids:
        grids["wind_speed_10m"] = with_values(grids["wind_u_10m"], wind_speed(grids["wind_u_10m"].values,
                                                                              grids["wind_v_10m"].values))
    return grids, acc


def write_step(folder: Path, step: int, valid_at: str, grids: dict) -> dict[str, tuple[float, float]]:
    """Escribe un JSON por variable; devuelve {variable: (mín, máx)} del paso."""
    ranges = {}
    for var, g in grids.items():
        payload = {"step_h": step, "valid_at": valid_at, "bbox": g.bbox, "nx": g.nx, "ny": g.ny, "dx": g.dx,
                   "dy": g.dy, **encode(g.values)}
        (folder / var).mkdir(parents=True, exist_ok=True)
        (folder / var / f"{step:03d}.json").write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        ranges[var] = (payload["min"], payload["max"])
    return ranges


class ModelosPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self.root = Path(ctx.settings.data_dir) / SOURCE
        self._sem = asyncio.Semaphore(CONCURRENCY)
        ctx.add_task("icon-eu", self.ingest_icon_eu, "25 * * * *", run_on_start=True)
        ctx.add_task("ecmwf-ifs", self.ingest_ecmwf, "40 * * * *", run_on_start=True)
        ctx.add_task("ecmwf-aifs", self.ingest_aifs, "50 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/catalogo", summary="Modelos, pasada vigente, variables y pasos disponibles")
        async def catalog():
            models = []
            for model in MODELOS.values():
                snap = await ctx.store.get_snapshot(SOURCE, f"catalog:{model.id}", allow_expired=True)
                models.append(snap["data"] if snap else {"model": model.id, "name": model.nombre,
                                                         "coverage": model.cobertura, "status": "pending"})
            return envelope({"models": models}, sources=[SOURCE],
                            license_notices=[NOTICES[m["model"]] for m in models if m.get("status") == "ok"],
                            freshness=await ctx.freshness([SOURCE]))

        @router.get("/{modelo}/{variable}/{paso}", summary="Malla de una variable en un paso de la pasada vigente")
        async def grid(modelo: str, variable: str, paso: Annotated[int, PathParam(ge=0, le=384)]):
            if modelo not in MODELOS or variable not in VARIABLES:
                raise ApiError(404, "NOT_FOUND", f"Modelo o variable desconocidos: {modelo}/{variable}")
            snap = await ctx.store.get_snapshot(SOURCE, f"catalog:{modelo}", allow_expired=True)
            path = self.root / modelo / snap["data"]["cycle"] / variable / f"{paso:03d}.json" if snap else None
            if path is None or not path.exists():
                raise ApiError(404, "NOT_FOUND", f"Sin malla de {modelo}/{variable} en +{paso} h")
            data = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
            unit, label = VARIABLES[variable]
            return envelope({"model": modelo, "variable": variable, "unit": unit, "label": label,
                             "issued_at": snap["data"]["issued_at"], **data},
                            sources=[SOURCE], license_notices=[NOTICES[modelo]])

        @router.get("/{modelo}/{variable}/{paso}/cambio",
                    summary="Cambio de la malla respecto a la pasada anterior, a la misma hora válida")
        async def change(modelo: str, variable: str, paso: Annotated[int, PathParam(ge=0, le=384)]):
            if modelo not in MODELOS or variable not in VARIABLES:
                raise ApiError(404, "NOT_FOUND", f"Modelo o variable desconocidos: {modelo}/{variable}")
            cur = await ctx.store.get_snapshot(SOURCE, f"catalog:{modelo}", allow_expired=True)
            prev = await ctx.store.get_snapshot(SOURCE, f"catalog:{modelo}:anterior", allow_expired=True)
            if not cur or not prev:
                raise ApiError(404, "NOT_FOUND", f"{modelo}: todavía no hay una pasada anterior con la que comparar")
            cur, prev = cur["data"], prev["data"]
            gap = int((parse_iso(cur["issued_at"]) - parse_iso(prev["issued_at"])).total_seconds() // 3600)
            paths = (self.root / modelo / cur["cycle"] / variable / f"{paso:03d}.json",
                     self.root / modelo / prev["cycle"] / variable / f"{paso + gap:03d}.json")
            if not all(p.exists() for p in paths):
                raise ApiError(404, "NOT_FOUND", f"Sin las dos mallas de {modelo}/{variable} para +{paso} h")
            a, b = [json.loads(await asyncio.to_thread(p.read_text, encoding="utf-8")) for p in paths]
            try:
                diff = difference(a, b, a["nx"], a["ny"])
            except ValueError as e:
                raise ApiError(409, "GRID_MISMATCH", f"{modelo}: {e}") from None
            unit, label = VARIABLES[variable]
            meta = {k: a[k] for k in ("step_h", "valid_at", "bbox", "nx", "ny", "dx", "dy")}
            return envelope({"model": modelo, "variable": variable, "unit": unit, "label": label, "kind": "difference",
                             "issued_at": cur["issued_at"], "previous_issued_at": prev["issued_at"],
                             "previous_step_h": paso + gap, **meta, **diff},
                            sources=[SOURCE], license_notices=[NOTICES[modelo]])

        ctx.add_router(router)

    async def ingest_icon_eu(self, force: bool = False) -> None:
        await self.ingest("icon-eu", force)

    async def ingest_ecmwf(self, force: bool = False) -> None:
        await self.ingest("ecmwf-ifs", force)

    async def ingest_aifs(self, force: bool = False) -> None:
        await self.ingest("ecmwf-aifs", force)

    async def ingest(self, model_id: str, force: bool = False) -> None:
        model = MODELOS[model_id]
        settings = await self.ctx.plugin_settings()
        if not settings[ENABLED[model_id]]:
            return
        cycles = {int(h) for h in str(settings["ciclos"]).replace(" ", "").split(",") if h.isdigit()}
        steps = model.pasos(int(settings["horas"]), int(settings["cada_h"]))
        state_key = f"modelos:{model_id}:ciclo"
        async with self.ctx.ingest(SOURCE, model_id) as run:
            for run_time in model.candidatas(utcnow(), cycles)[:2]:
                if not force and await self.ctx.store.kv_get(state_key) == ciclo_id(run_time):
                    return                              # la más reciente disponible ya está guardada
                available = await self._available(model, run_time, steps[-1])
                run.calls += 1
                if available:
                    run.add(await self._ingest_cycle(model, run_time, steps, run))
                    await self.ctx.store.kv_set(state_key, ciclo_id(run_time))
                    return

    async def _available(self, model: Modelo, run_time: datetime, last_step: int) -> bool:
        url = (icon_url(run_time, model.campos[-1].clave, last_step) if model.id == "icon-eu"
               else ecmwf_url(run_time, last_step, "index", model.ruta))
        return (await self.ctx.http.request("HEAD", url)).status_code == 200

    async def _ingest_cycle(self, model: Modelo, run_time: datetime, steps: list[int], run) -> IngestResult:
        cycle = ciclo_id(run_time)
        tmp = self.root / model.id / f"{cycle}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        ranges: dict[str, list[float]] = {}
        meta, prev_acc, prev_step, written = None, None, 0, 0
        for step in steps:
            fields = await self._fetch_step(model, run_time, step, run)
            grids, prev_acc = await asyncio.to_thread(build_step, model, fields, prev_acc, step - prev_step)
            prev_step = step
            valid_at = iso(run_time + timedelta(hours=step))
            step_ranges = await asyncio.to_thread(write_step, tmp, step, valid_at, grids)
            written += len(step_ranges)
            for var, (lo, hi) in step_ranges.items():
                if lo is not None:
                    cur = ranges.setdefault(var, [lo, hi])
                    cur[0], cur[1] = min(cur[0], lo), max(cur[1], hi)
            meta = meta or next(iter(grids.values()))
        final = self.root / model.id / cycle
        shutil.rmtree(final, ignore_errors=True)
        tmp.rename(final)
        for old in sorted(p for p in (self.root / model.id).iterdir() if p.is_dir() and p.suffix != ".tmp")[:-KEEP]:
            shutil.rmtree(old, ignore_errors=True)
        catalog = {"model": model.id, "name": model.nombre, "status": "ok", "cycle": cycle,
                   "issued_at": iso(run_time), "resolution_km": model.resolucion_km, "coverage": model.cobertura,
                   "attribution": model.atribucion, "bbox": meta.bbox, "nx": meta.nx, "ny": meta.ny, "dx": meta.dx,
                   "dy": meta.dy,
                   "variables": {v: {"unit": VARIABLES[v][0], "label": VARIABLES[v][1], "min": r[0], "max": r[1]}
                                 for v, r in sorted(ranges.items())},
                   "steps": [{"step_h": s, "valid_at": iso(run_time + timedelta(hours=s))} for s in steps]}
        await self._keep_previous(model, cycle, catalog)
        await self.ctx.store.put_snapshot(SOURCE, f"catalog:{model.id}", catalog, CATALOG_TTL_S)
        return IngestResult(read=written, accepted=written)

    async def _keep_previous(self, model: Modelo, cycle: str, catalog: dict) -> None:
        """La pasada vigente pasa a ser la anterior (para comparar emisiones) si sus mallas siguen en disco."""
        key = f"catalog:{model.id}:anterior"
        old = await self.ctx.store.get_snapshot(SOURCE, f"catalog:{model.id}", allow_expired=True)
        if old and old["data"].get("cycle") != cycle:
            prev = old["data"]
            await self.ctx.store.put_snapshot(SOURCE, key, {k: v for k, v in prev.items() if k != "previous"},
                                              CATALOG_TTL_S)
        else:                                   # la misma pasada otra vez: se conserva la anterior que hubiera
            snap = await self.ctx.store.get_snapshot(SOURCE, key, allow_expired=True)
            prev = snap["data"] if snap else None
        if prev and (self.root / model.id / prev["cycle"]).is_dir():
            catalog["previous"] = {"cycle": prev["cycle"], "issued_at": prev["issued_at"]}

    async def _fetch_step(self, model: Modelo, run_time: datetime, step: int, run) -> dict[str, grib.Field]:
        """Descarga los campos de un paso y los decodifica: {clave del campo: Field}."""
        async def get(url: str, headers: dict | None = None) -> bytes:
            async with self._sem:
                resp = await self.ctx.http.get(url, headers=headers)
            run.calls += 1
            if resp.status_code not in (200, 206):
                raise SourceUnavailable(SOURCE, f"{model.id}: HTTP {resp.status_code} en +{step} h")
            return resp.content

        if model.id == "icon-eu":
            bodies = await asyncio.gather(*(get(icon_url(run_time, c.clave, step)) for c in model.campos))
        else:
            index = (await get(ecmwf_url(run_time, step, "index", model.ruta))).decode("utf-8")
            spans = ecmwf_rangos(index, [c.clave for c in model.campos])
            missing = [c.clave for c in model.campos if c.clave not in spans]
            if missing:
                raise SourceUnavailable(SOURCE, f"{model.id}: el índice de +{step} h no trae {missing}")
            url = ecmwf_url(run_time, step, "grib2", model.ruta)
            # Si el servidor ignora Range (200 con el fichero entero), se busca el mensaje dentro
            bodies = await asyncio.gather(*(get(url, {"Range": f"bytes={o}-{o + n - 1}"})
                                            for o, n in (spans[c.clave] for c in model.campos)))
        out = {}
        for campo, body in zip(model.campos, bodies, strict=True):
            out[campo.clave] = grib.pick(await asyncio.to_thread(grib.messages, body), campo.short_name)
        return out


def create_plugin() -> Plugin:
    return ModelosPlugin()

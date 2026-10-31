"""Entrada de mensajes canónicos de los sidecars. Exige el scope ingest:<schema>."""

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, ValidationError

from dash_core.auth import grants
from dash_core.envelope import envelope
from dash_core.errors import ApiError
from dash_core.plugins.base import publish_ingest
from dash_core.responses import IngestOutcome, ok
from dash_core.schemas import MAX_ITEMS, SCHEMAS, json_schema
from dash_core.store import IngestResult

from ..security import authenticate

router = APIRouter(prefix="/ingest", tags=["ingest"])


class IngestBody(BaseModel):
    items: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_ITEMS)


@router.get("/schemas", responses=ok(dict[str, dict[str, Any]]))
async def schemas(request: Request):
    """Esquemas JSON aceptados (los mismos que packages/schemas/)."""
    await authenticate(request)
    return envelope({name: json_schema(name) for name in SCHEMAS})


@router.post("/{schema}", responses=ok(IngestOutcome))
async def ingest(schema: str, body: IngestBody, request: Request):
    principal = await authenticate(request)
    if schema not in SCHEMAS:
        raise ApiError(404, "NOT_FOUND", f"Esquema desconocido: {schema}", {"schemas": sorted(SCHEMAS)})
    if not grants(principal.scopes, f"ingest:{schema}"):
        raise ApiError(403, "INSUFFICIENT_SCOPE", f"Falta el scope ingest:{schema}", {"required": f"ingest:{schema}"})
    model = SCHEMAS[schema]
    parsed, errors = [], []
    for i, raw in enumerate(body.items):
        try:
            parsed.append(model.model_validate(raw))
        except ValidationError as exc:
            errors.append({"index": i, "errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]})
    if errors and not parsed:
        raise ApiError(400, "INVALID_PARAMETER", "Ningún elemento válido", {"rejected": errors[:50]})

    store, bus = request.app.state.store, request.app.state.bus
    by_source: dict[str, list] = defaultdict(list)
    for item in parsed:
        by_source[item.source].append(item)
    totals = IngestResult(rejected=len(errors))
    for source, items in by_source.items():
        product = f"ingest:{schema}"
        run_id = await store.start_run(source, product, trigger="ingest")
        result = await _write(store, schema, items)
        status = "partial" if errors else "success"
        await store.finish_run(run_id, result, status=status)
        publish_ingest(bus, source, product, status, result)
        totals.add(result)
    return envelope({"schema": schema, "read": len(body.items), "accepted": totals.accepted,
                     "updated": totals.updated, "duplicates": totals.duplicates, "rejected": totals.rejected,
                     "errors": errors[:50]}, sources=sorted(by_source))


async def _write(store, schema: str, items: list) -> IngestResult:
    records = [i.to_record() for i in items]
    if schema == "observation":
        return await store.upsert_observations(records)
    if schema == "event":
        return await store.upsert_events(records)
    if schema == "series_point":
        return await store.upsert_series(records)
    if schema == "alert":
        return await store.upsert_alerts(records)
    labels = {(i.object_type, i.object_id): {"label": i.label, "properties": i.properties, "source": i.source}
              for i in items if i.label or i.properties}
    return await store.add_track_points(records, labels or None)

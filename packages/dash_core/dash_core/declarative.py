"""Motor de conectores declarativos (C-REST).

Un plugin sin código Python declara en plugin.yaml una lista `components`, por ejemplo:

    components:
      - id: day
        kind: events                       # events | series
        schedule: "*/5 * * * *"
        run_on_start: true
        request: { url: https://…/all_day.geojson, params: {…} }
        items: features                     # ruta a la lista ('' = la raíz)
        filter: { path: geometry.type, equals: Point }
        map:
          external_id: id
          type: { value: earthquake }
          title: properties.title
          magnitude: properties.mag
          lat: geometry.coordinates[1]
          started_at: { path: properties.time, format: epoch_ms }

Rutas con puntos e índices ('a.b[0].c'). Un valor puede ser una ruta (texto) o un dict con
`path`, `paths` (alternativas), `value` (literal), `template` ('{a.b}-{c}'),
`format` (epoch_ms | epoch_s | iso), `map` (tabla), `default`, `scale`.
Plantillas en params: {secret:nombre}, {now-<horas>h:fmt} (fmt = iso | date).
"""

import re
from datetime import timedelta
from typing import Any

from .store.models import Event, IngestResult, SeriesPoint
from .timeutil import from_epoch, iso, norm_iso, utcnow

_TOKEN = re.compile(r"([^.\[\]]+)|\[(\d+)\]")
_TEMPLATE = re.compile(r"\{(secret:[a-z0-9_]+|now-\d+h:(?:iso|date))\}")
_PLACEHOLDER = re.compile(r"\{([A-Za-z0-9_.\[\]]+)\}")


def resolve(obj: Any, path: str) -> Any:
    if path in ("", "$"):
        return obj
    cur = obj
    for name, index in _TOKEN.findall(path):
        if cur is None:
            return None
        if index:
            i = int(index)
            cur = cur[i] if isinstance(cur, list) and -len(cur) <= i < len(cur) else None
        else:
            cur = cur.get(name) if isinstance(cur, dict) else None
    return cur


def extract(item: Any, spec: Any) -> Any:
    if isinstance(spec, str):
        return resolve(item, spec)
    if not isinstance(spec, dict):
        return spec
    if "value" in spec:
        return spec["value"]
    if "template" in spec:
        return _PLACEHOLDER.sub(lambda mt: str(resolve(item, mt.group(1))), spec["template"])
    if "paths" in spec:  # alternativas: la primera no nula
        v = next((x for x in (resolve(item, p) for p in spec["paths"]) if x is not None), None)
    else:
        v = resolve(item, spec.get("path", ""))
    if v is None:
        return spec.get("default")
    if "map" in spec:
        v = spec["map"].get(str(v), spec.get("default", v))
    fmt = spec.get("format")
    if fmt == "epoch_ms":
        v = from_epoch(float(v), "ms")
    elif fmt == "epoch_s":
        v = from_epoch(float(v), "s")
    elif fmt == "iso":
        v = norm_iso(str(v))
    if "scale" in spec and v is not None:
        v = float(v) * spec["scale"]
    return v


def _passes(item: Any, flt: dict | None) -> bool:
    if not flt:
        return True
    v = resolve(item, flt["path"])
    if "equals" in flt:
        return v == flt["equals"]
    if "in" in flt:
        return v in flt["in"]
    if "not_null" in flt:
        return v is not None
    return True


def render_params(params: dict[str, Any], secrets) -> dict[str, Any]:
    def sub(match: re.Match) -> str:
        token = match.group(1)
        if token.startswith("secret:"):
            value = secrets.get(token[7:])
            if value is None:
                raise LookupError(f"falta el secreto {token[7:]}")
            return value
        hours, fmt = re.match(r"now-(\d+)h:(\w+)", token).groups()
        t = utcnow() - timedelta(hours=int(hours))
        return iso(t) if fmt == "iso" else t.strftime("%Y-%m-%d")
    return {k: _TEMPLATE.sub(sub, v) if isinstance(v, str) else v for k, v in params.items()}


def map_items(component: dict, payload: Any, source: str) -> tuple[list, IngestResult]:
    """Convierte la respuesta en Event o SeriesPoint según `kind`. Devuelve (registros, contadores)."""
    items = resolve(payload, component.get("items", ""))
    if not isinstance(items, list):
        items = []
    m = component["map"]
    out: list = []
    result = IngestResult()
    for item in items:
        if not _passes(item, component.get("filter")):
            continue
        result.read += 1
        try:
            if component["kind"] == "events":
                props = {k: extract(item, v) for k, v in (component.get("properties") or {}).items()}
                ev = Event(
                    source=source,
                    external_id=str(extract(item, m["external_id"])),
                    type=str(extract(item, m["type"])),
                    started_at=extract(item, m["started_at"]),
                    lat=_num(extract(item, m.get("lat"))),
                    lon=_num(extract(item, m.get("lon"))),
                    title=extract(item, m.get("title")),
                    magnitude=_num(extract(item, m.get("magnitude"))),
                    magnitude_unit=extract(item, m.get("magnitude_unit")),
                    depth_km=_num(extract(item, m.get("depth_km"))),
                    updated_at=extract(item, m.get("updated_at")),
                    url=extract(item, m.get("url")),
                    geometry=extract(item, m["geometry"]) if m.get("geometry") else None,
                    properties={k: v for k, v in props.items() if v is not None},
                )
                if not ev.external_id or ev.external_id == "None" or not ev.started_at:
                    raise ValueError("sin id o fecha")
                out.append(ev)
            elif component["kind"] == "series":
                out.append(SeriesPoint(
                    source=source,
                    series_key=extract(item, m["series_key"]),
                    at=extract(item, m["at"]),
                    value=_num(extract(item, m["value"])),
                    region=extract(item, m.get("region")) or "global",
                    unit=extract(item, m.get("unit")),
                    kind=extract(item, m.get("kind")) or "observed",
                ))
            else:
                raise ValueError(f"kind desconocido: {component['kind']}")
        except (KeyError, TypeError, ValueError):
            result.rejected += 1
    return out, result


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

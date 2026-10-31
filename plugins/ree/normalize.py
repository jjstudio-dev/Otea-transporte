"""Normalización pura (sin E/S) de REData (apidatos.ree.es) a series canónicas.

Las respuestas siguen JSON:API: `included[]` con un bloque por indicador (`id` estable) y sus `values`
(`value`, `datetime` con desfase de Madrid). Se buscan los bloques por id, no por posición.
"""

from dash_core.sdk import SeriesPoint, norm_iso

SOURCE = "ree"
REGION = "es-peninsula"

# id de REData → (series_key, kind, factor a unidades SI, unidad)
PRICES = {"1001": ("ree.price_pvpc", "observed", 1.0, "EUR/MWh"),
          "600": ("ree.price_spot", "observed", 1.0, "EUR/MWh")}
DEMAND = {"2037": ("ree.demand", "observed", 1e6, "W"),       # MW → W
          "2052": ("ree.demand", "forecast", 1e6, "W")}
RENEWABLE, NON_RENEWABLE = "10299", "10298"                   # generación diaria en MWh (balance)


def _blocks(payload: dict) -> dict[str, dict]:
    out = {}
    for inc in payload.get("included") or []:
        attrs = inc.get("attributes") or {}
        out[str(inc.get("id"))] = attrs
        for sub in attrs.get("content") or []:   # balance: bloques anidados
            out[str(sub.get("id"))] = sub.get("attributes") or {}
    return out


def series_points(payload: dict, wanted: dict[str, tuple[str, str, float, str]]) -> list[SeriesPoint]:
    blocks = _blocks(payload)
    points = []
    for block_id, (key, kind, factor, unit) in wanted.items():
        for v in (blocks.get(block_id) or {}).get("values") or []:
            if v.get("value") is None or not v.get("datetime"):
                continue
            points.append(SeriesPoint(SOURCE, key, norm_iso(v["datetime"]), float(v["value"]) * factor,
                                      region=REGION, unit=unit, kind=kind))
    return points


def renewable_share(payload: dict) -> list[SeriesPoint]:
    """Fracción renovable diaria (0–1) = generación renovable / (renovable + no renovable)."""
    blocks = _blocks(payload)
    ren = {v["datetime"]: v["value"] for v in (blocks.get(RENEWABLE) or {}).get("values") or []}
    non = {v["datetime"]: v["value"] for v in (blocks.get(NON_RENEWABLE) or {}).get("values") or []}
    points = []
    for day in sorted(ren.keys() & non.keys()):
        total = (ren[day] or 0) + (non[day] or 0)
        if total > 0:
            points.append(SeriesPoint(SOURCE, "ree.renewable_share", norm_iso(day), ren[day] / total,
                                      region=REGION, unit="1", kind="observed"))
    return points


def error_detail(payload: dict) -> str | None:
    errors = payload.get("errors") if isinstance(payload, dict) else None
    return errors[0].get("detail") if errors else None

"""Fecha de la foto de Esri: normalización pura de la capa «Citations» de World_Imagery (sin E/S)."""

from datetime import UTC, datetime


def pick_source(payload: dict, level: int) -> dict | None:
    """La fuente que Esri dibuja en ese nivel de zoom: la de `MinMapLevel`..`MaxMapLevel` que lo contiene y, si hay
    varias, la más fina. `date` es AAAA-MM-DD, o `null` si el servicio no la da (p. ej. TerraColor, de baja resolución).
    Devuelve `null` si el punto no tiene cobertura en ese nivel."""
    best = None
    for feature in payload.get("features") or []:
        a = feature.get("attributes") or {}
        lo, hi = a.get("MinMapLevel"), a.get("MaxMapLevel")
        if lo is None or hi is None or not lo <= level <= hi:
            continue
        res = a.get("SRC_RES")
        if best is None or (res is not None and (best["resolution_m"] is None or res < best["resolution_m"])):
            ms = a.get("SRC_DATE2")
            best = {
                "source": a.get("NICE_NAME"),
                "date": datetime.fromtimestamp(ms / 1000, UTC).date().isoformat() if ms else None,
                "resolution_m": res,
            }
    return best

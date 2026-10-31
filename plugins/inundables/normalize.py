"""Normalización pura del addon inundables (sin E/S; se prueba con respuestas reales de GetFeatureInfo)."""

from typing import Any

# Periodo de retorno → capa del GeoServer del MITECO
LAYERS = {"T10": "Zi_laminas_q10", "T100": "Zi_laminas_q100", "T500": "Zi_laminas_q500"}
HALF_BOX_DEG = 0.01
# Regla compuesta: el nivel del aviso sube uno si la ubicación está en zona inundable
LEVEL_UP = {"yellow": "orange", "orange": "red", "red": "red"}


def gfi_params(layer: str, lat: float, lon: float, buffer_px: int = 0) -> dict[str, Any]:
    """GetFeatureInfo (WMS 1.1.1, ejes lon/lat) en el centro de un bbox de ±0,01° y 101 px."""
    d = HALF_BOX_DEG
    return {"service": "WMS", "version": "1.1.1", "request": "GetFeatureInfo", "layers": layer, "query_layers": layer,
            "srs": "EPSG:4326", "bbox": f"{lon - d:.5f},{lat - d:.5f},{lon + d:.5f},{lat + d:.5f}",
            "width": 101, "height": 101, "x": 50, "y": 50, "info_format": "application/json", "feature_count": 5,
            "buffer": buffer_px}


def _first(props: dict[str, Any], *names: str) -> Any:
    return next((props[n] for n in names if props.get(n)), None)


def parse_gfi(payload: dict[str, Any]) -> dict[str, Any]:
    feats = payload.get("features") or []
    props = (feats[0].get("properties") or {}) if feats else {}
    return {"in_zone": bool(feats), "zone": _first(props, "Zona", "ZONA"),
            "info_url": _first(props, "Información", "Informacion"),
            "document": _first(props, "Documento", "DOCUMENTO")}


def status_text(data: dict[str, Any]) -> str:
    inside = data.get("in_zone") or {}
    for period, text in (("T10", "frecuente (10 años)"), ("T100", "media (100 años)"), ("T500", "rara (500 años)")):
        if inside.get(period):
            return f"Dentro de zona inundable de probabilidad {text}"
    if data.get("near_t100_500m"):
        return "Fuera de zona inundable, pero a menos de ~500 m de la de 100 años"
    return "Fuera de las zonas inundables cartografiadas (10, 100 y 500 años)"

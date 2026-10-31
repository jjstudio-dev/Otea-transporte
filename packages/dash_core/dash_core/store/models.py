"""Registros canónicos que los plugins entregan al almacén (independientes del motor de BD).

Instantes: texto ISO UTC con 'Z' (ver dash_core.timeutil). site_key: 'c:<lat2>,<lon2>' para una
celda de 0,01° o 's:<fuente>:<id-estación>' para una estación.
"""

from dataclasses import dataclass, field
from typing import Any


def cell_key(lat: float, lon: float) -> str:
    return f"c:{round(lat, 2):.2f},{round(lon, 2):.2f}"


def station_key(source: str, external_id: str) -> str:
    return f"s:{source}:{external_id}"


@dataclass(frozen=True)
class Observation:
    source: str
    kind: str            # measured | model_current | reanalysis | derived
    site_key: str
    variable: str
    observed_at: str
    value: float | None
    quality: str = "ok"


@dataclass(frozen=True)
class Forecast:
    source: str
    model: str
    site_key: str
    variable: str
    resolution: str      # hourly | daily
    issued_at: str
    valid_at: str
    value: float | None


@dataclass
class Event:
    source: str
    external_id: str
    type: str            # earthquake | fire | volcano | tropical_cyclone | storm_cell | flood | disaster | …
    started_at: str
    lat: float | None = None
    lon: float | None = None
    title: str | None = None
    magnitude: float | None = None
    magnitude_unit: str | None = None
    depth_km: float | None = None
    updated_at: str | None = None
    ended_at: str | None = None
    url: str | None = None
    origin: str = "official"   # official | model | derived
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SeriesPoint:
    source: str
    series_key: str
    at: str
    value: float | None
    region: str = "global"
    unit: str | None = None
    kind: str = "observed"   # observed | forecast | estimate | derived


SEVERITIES = ("unknown", "minor", "moderate", "severe", "extreme")   # orden CAP 1.2, de menos a más


@dataclass
class Alert:
    """Aviso oficial (CAP 1.2, motor C-CAP): un registro por identificador CAP.

    `level` es el nivel de aviso de Meteoalarm/AEMET (green|yellow|orange|red) y `hazard` el fenómeno
    normalizado (rain, wind, thunderstorm, snow-ice, fog, high-temperature, coastal-event, avalanches…).
    `areas` = [{"name": "Poniente y Almería Capital", "geocodes": {"EMMA_ID": "ES072"}}]. `geometry`
    (GeoJSON) solo si el CAP trae polígonos.
    """

    source: str
    external_id: str     # identifier del CAP
    event: str
    severity: str        # unknown | minor | moderate | severe | extreme
    sent: str
    expires: str
    onset: str | None = None
    status: str = "actual"     # actual | superseded | cancelled | exercise | test
    msg_type: str = "alert"    # alert | update | cancel
    certainty: str | None = None
    urgency: str | None = None
    level: str | None = None
    hazard: str | None = None
    headline: str | None = None
    description: str | None = None
    instruction: str | None = None
    language: str | None = None
    sender: str | None = None
    web: str | None = None
    areas: list[dict[str, Any]] = field(default_factory=list)
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TrackPoint:
    object_type: str      # aircraft | vessel | satellite | balloon | mesh_node
    object_id: str
    at: str
    lat: float
    lon: float
    source: str
    alt_m: float | None = None
    heading_deg: float | None = None
    speed_ms: float | None = None


@dataclass
class IngestResult:
    read: int = 0
    accepted: int = 0
    duplicates: int = 0
    rejected: int = 0
    updated: int = 0      # filas que ya existían y cambiaron (eventos y series)
    # Resumen de lo nuevo o cambiado para el bus: lo publica ctx.ingest al cerrar la ejecución
    changes: list[dict] = field(default_factory=list)

    def add(self, other: "IngestResult") -> "IngestResult":
        self.read += other.read
        self.accepted += other.accepted
        self.duplicates += other.duplicates
        self.rejected += other.rejected
        self.updated += other.updated
        self.changes.extend(other.changes)
        return self

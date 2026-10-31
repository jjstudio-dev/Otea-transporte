"""Esquemas canónicos de entrada.

Un sidecar (receptor SDR, estación local, otro proceso) envía mensajes canónicos a `POST /v1/ingest/{schema}`
con una key de scope `ingest:<schema>`. Así un avión llega igual desde adsb.lol o desde tu antena, y el
mapa no nota la diferencia. Los JSON Schema publicados están en packages/schemas/ (python tasks.py schemas).

Instantes: ISO 8601 (se normalizan a UTC con 'Z'). Unidades SI. `null` si un dato es desconocido.
Pendientes (sin tabla aún): GridFrame, ImageFrame y MeshMessage.
"""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from .store.models import SEVERITIES, Alert, Event, Observation, SeriesPoint, TrackPoint
from .timeutil import norm_iso


def _iso(value: str) -> str:
    try:
        return norm_iso(value)
    except ValueError as exc:
        raise ValueError(f"instante ISO 8601 inválido: {value!r}") from exc


IsoUtc = Annotated[str, AfterValidator(_iso), Field(examples=["2026-10-20T12:00:00Z"])]
Lat = Annotated[float, Field(ge=-90, le=90)]
Lon = Annotated[float, Field(ge=-180, le=180)]
Name = Annotated[str, Field(min_length=1, max_length=120)]


class _Canonical(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ObservationIn(_Canonical):
    """Medición o estimación puntual en una celda (`c:<lat2>,<lon2>`) o estación (`s:<fuente>:<id>`)."""

    source: Name
    kind: Literal["measured", "model_current", "reanalysis", "derived"] = "measured"
    site_key: Annotated[str, Field(pattern=r"^(c:-?\d+\.\d{2},-?\d+\.\d{2}|s:[^:]+:.+)$")]
    variable: Name
    observed_at: IsoUtc
    value: float | None
    quality: Literal["ok", "suspect", "bad"] = "ok"

    def to_record(self) -> Observation:
        return Observation(self.source, self.kind, self.site_key, self.variable, self.observed_at, self.value,
                           self.quality)


class EventIn(_Canonical):
    """Evento con identificador estable en su fuente (terremoto, incendio, aviso local…)."""

    source: Name
    external_id: Annotated[str, Field(min_length=1, max_length=200)]
    type: Name
    started_at: IsoUtc
    lat: Lat | None = None
    lon: Lon | None = None
    title: str | None = None
    magnitude: float | None = None
    magnitude_unit: str | None = None
    depth_km: float | None = None
    updated_at: IsoUtc | None = None
    ended_at: IsoUtc | None = None
    url: str | None = None
    origin: Literal["official", "model", "derived"] = "official"
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] = {}

    def to_record(self) -> Event:
        return Event(**self.model_dump())


class PositionIn(_Canonical):
    """Objeto móvil: avión (ICAO hex), barco (MMSI), satélite (NORAD), globo o nodo de malla."""

    source: Name
    object_type: Literal["aircraft", "vessel", "satellite", "balloon", "mesh_node"]
    object_id: Annotated[str, Field(min_length=1, max_length=64)]
    at: IsoUtc
    lat: Lat
    lon: Lon
    alt_m: float | None = None
    heading_deg: Annotated[float, Field(ge=0, le=360)] | None = None
    speed_ms: Annotated[float, Field(ge=0)] | None = None
    label: str | None = None
    properties: dict[str, Any] = {}

    def to_record(self) -> TrackPoint:
        return TrackPoint(self.object_type, self.object_id, self.at, self.lat, self.lon, self.source,
                          self.alt_m, self.heading_deg, self.speed_ms)


class SeriesPointIn(_Canonical):
    """Valor de una serie escalar (índice Kp, nivel de un embalse, recuento…)."""

    source: Name
    series_key: Name
    at: IsoUtc
    value: float | None
    region: Name = "global"
    unit: str | None = None
    kind: Literal["observed", "forecast", "estimate", "derived"] = "observed"

    def to_record(self) -> SeriesPoint:
        return SeriesPoint(self.source, self.series_key, self.at, self.value, self.region, self.unit, self.kind)


class AlertIn(_Canonical):
    """Aviso oficial o local (CAP 1.2 normalizado): mismo modelo que los de Meteoalarm o AEMET."""

    source: Name
    external_id: Annotated[str, Field(min_length=1, max_length=300)]
    event: Name
    severity: Literal[SEVERITIES] = "unknown"  # type: ignore[valid-type]
    sent: IsoUtc
    expires: IsoUtc
    onset: IsoUtc | None = None
    status: Literal["actual", "superseded", "cancelled", "exercise", "test"] = "actual"
    msg_type: Literal["alert", "update", "cancel"] = "alert"
    certainty: str | None = None
    urgency: str | None = None
    level: Literal["green", "yellow", "orange", "red"] | None = None
    hazard: str | None = None
    headline: str | None = None
    description: str | None = None
    instruction: str | None = None
    language: str | None = None
    sender: str | None = None
    web: str | None = None
    areas: list[dict[str, Any]] = []
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] = {}

    def to_record(self) -> Alert:
        return Alert(**self.model_dump())


SCHEMAS: dict[str, type[_Canonical]] = {
    "observation": ObservationIn,
    "event": EventIn,
    "position": PositionIn,
    "series_point": SeriesPointIn,
    "alert": AlertIn,
}
MAX_ITEMS = 5000


def json_schema(name: str) -> dict:
    model = SCHEMAS[name]
    schema = model.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = f"https://dash-tiempo.local/schemas/{name}.schema.json"
    return schema

"""Esquemas de respuesta de /v1: documentan los cuerpos en el OpenAPI para que los SDK los tipen.

Solo describen; no filtran ni validan en tiempo de ejecución (las rutas siguen devolviendo `envelope(...)`).
Todos admiten campos extra: añadir un campo es compatible, quitarlo o cambiar su tipo no (lo vigila
tools/openapi_snapshot.py). tests/test_response_models.py valida las respuestas reales contra ellos.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .envelope import Freshness, LicenseNotice

Point = tuple[str, float | None]                          # [instante ISO, valor]


class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class Meta(_Open):
    generated_at: str
    sources: list[str]
    freshness: dict[str, Freshness]
    license_notices: list[LicenseNotice]
    connectivity: str
    warnings: list[str]
    total_count: int | None = None


class Envelope[T](_Open):
    data: T
    meta: Meta


class ErrorDetail(_Open):
    code: str
    message: str
    details: dict[str, Any]
    trace_id: str | None = None


class ErrorBody(BaseModel):
    error: ErrorDetail


# ------------------------------------------------------------------ estado
class Health(_Open):
    status: str
    version: str


class DiskState(_Open):
    ok: bool
    state: Literal["ok", "warn", "act", "critical"]
    used_ratio: float | None = None
    free_bytes: int | None = None
    total_bytes: int | None = None


class ReadyChecks(_Open):
    store: dict[str, Any]
    disk: DiskState
    scheduler: str
    connectivity: dict[str, Any]
    plugins: dict[str, int]
    last_backup: str | None = None


class Ready(_Open):
    ready: bool
    checks: ReadyChecks
    plugins: dict[str, str]


class TaskRef(_Open):
    name: str
    schedule: str | None = None


class PluginInfo(_Open):
    id: str
    status: Literal["loaded", "needs_key", "needs_device", "needs_dependency", "error", "disabled"]
    error: str | None = None
    origin: str
    name: str | None = None
    version: str | None = None
    category: str | None = None
    description: str | None = None
    network: str | None = None
    offline: str | None = None
    provides: dict[str, Any] | None = None
    attribution: str | None = None
    tasks: list[TaskRef]
    layers: list[str]
    missing_secrets: list[str]
    missing_packages: list[str]
    install_hint: str | None = None
    web_entry: str | None = None
    coverage: dict[str, Any] | None = None
    has_settings: bool = False
    enabled_desired: bool = True
    disabled_by_env: bool = False
    restart_pending: bool = False


class SourceSummary(_Open):
    source: str
    product: str
    runs: int
    ok: int
    accepted: int | None = None
    last_run: str | None = None
    last_status: str | None = None
    last_error: str | None = None
    last_success_at: str | None = None


class IngestRunRow(_Open):
    id: int
    source: str
    product: str
    trigger: str
    started_at: str
    finished_at: str | None = None
    status: str
    read_count: int | None = None
    accepted_count: int | None = None
    duplicate_count: int | None = None
    rejected_count: int | None = None
    calls_made: int | None = None
    error: str | None = None


class TaskState(_Open):
    name: str
    schedule: str | None = None
    run_on_start: bool
    last: dict[str, Any] | None = None


class Sources(_Open):
    summary: list[SourceSummary]
    recent_runs: list[IngestRunRow]
    tasks: list[TaskState]
    store: dict[str, int]


class Retention(_Open):
    source: str
    tables: dict[str, dict[str, int | None]]
    tiles: dict[str, Any]
    disk: DiskState
    cutoffs: dict[str, str]
    cutoffs_if_disk_full: dict[str, str]
    tiles_bytes: int
    note: str


class TaskTriggered(_Open):
    task: str
    started: bool
    already_running: bool


class ApiKey(_Open):
    id: str
    name: str
    scopes: list[str]
    rate_per_min: int | None = None
    created_at: str
    last_used_at: str | None = None
    revoked_at: str | None = None
    revoked: bool


class ApiKeyCreated(ApiKey):
    token: str


class KeyStatus(_Open):
    """Estado de una API key. Nunca incluye el valor."""
    name: str
    plugins: list[str]
    label: str | None = None
    renew_url: str | None = None
    lifetime_days: int | None = None
    notes: str | None = None
    present: bool
    status: Literal["missing", "unknown", "ok", "warn", "urgent", "expired"]
    expires_at: str | None = None
    days_left: float | None = None
    expiry_source: Literal["manual", "jwt", "estimated"] | None = None
    first_seen: str | None = None


class Revoked(_Open):
    revoked: str


class AuthStatus(_Open):
    auth_enabled: bool
    owner_configured: bool
    authenticated: bool
    setup_open: bool


class AuthResult(_Open):
    authenticated: bool


# ------------------------------------------------------------------ ubicaciones y tiempo
class Location(_Open):
    id: str
    name: str
    country: str | None = None
    admin1: str | None = None
    lat: float
    lon: float
    elevation_m: float | None = None
    timezone: str
    site_key: str
    watch_radius_km: int
    sort_order: int
    created_at: str
    extra: dict[str, Any]


class Deleted(_Open):
    deleted: str
    note: str | None = None


class GeocodeResult(_Open):
    name: str
    lat: float
    lon: float
    country: str | None = None
    country_code: str | None = None
    admin1: str | None = None
    admin2: str | None = None
    timezone: str | None = None
    elevation_m: float | None = None
    population: int | None = None
    feature_code: str | None = None


class CurrentValue(_Open):
    value: float | None
    observed_at: str
    source: str


class WeatherCurrent(_Open):
    location: Location
    values: dict[str, CurrentValue]


class ModelForecast(_Open):
    issued_at: str
    series: dict[str, list[Point]]


class WeatherForecast(_Open):
    location: Location
    resolution: Literal["hourly", "daily"]
    variables: list[str]
    models: dict[str, ModelForecast]


# ------------------------------------------------------------------ eventos, series y seguimiento
class EventRow(_Open):
    source: str
    external_id: str
    type: str
    origin: str | None = None
    title: str | None = None
    magnitude: float | None = None
    magnitude_unit: str | None = None
    depth_km: float | None = None
    lat: float | None = None
    lon: float | None = None
    geometry: dict[str, Any] | None = None
    started_at: str
    updated_at: str | None = None
    ended_at: str | None = None
    url: str | None = None
    properties: dict[str, Any]
    ingested_at: str | None = None
    changed_at: str | None = None


class EventNear(EventRow):
    distance_km: float


class EventFeature(_Open):
    type: Literal["Feature"]
    id: str
    geometry: dict[str, Any] | None
    properties: dict[str, Any]


class EventCollection(_Open):
    """GeoJSON: /v1/events no va en envelope, pero lleva el mismo `meta`."""
    type: Literal["FeatureCollection"]
    features: list[EventFeature]
    meta: Meta


class TimelineBucket(_Open):
    t: str
    type: str
    n: int
    max_mag: float | None = None


class EventStat(_Open):
    source: str
    type: str
    n: int
    first: str | None = None
    last: str | None = None


class SeriesInfo(_Open):
    series_key: str
    region: str
    kind: str
    source: str | None = None
    unit: str | None = None
    n: int
    first: str | None = None
    last: str | None = None


class ScalarPoint(_Open):
    t: str
    v: float | None
    region: str | None = None
    kind: str | None = None
    source: str | None = None


class TrackItem(_Open):
    id: str
    lat: float
    lon: float
    label: str | None = None


class Tracks(_Open):
    type: Literal["aircraft", "vessel"]
    updated_at: str | None = None
    items: list[TrackItem]


class TrackDetail(_Open):
    track: dict[str, Any] | None = None
    trail: list[dict[str, Any]]


# ------------------------------------------------------------------ historial
class VariableInfo(_Open):
    variable: str
    kind: str
    source: str
    n: int
    first: str | None = None
    last: str | None = None


class ForecastIssueInfo(_Open):
    model: str
    resolution: str
    issues: int
    last: str | None = None


class HistoryVariables(_Open):
    site_key: str
    observations: list[VariableInfo]
    forecasts: list[ForecastIssueInfo]


class HistorySeries(_Open):
    site_key: str
    variable: str
    agg: str
    stat: str
    points: list[Point]


class HistoryCompare(_Open):
    site_key: str
    variable: str
    stat: str
    normal: str
    days: list[str]
    years: dict[str, list[tuple[str, float | None]]]
    normal_band: list[tuple[str, float | None, float | None, float | None]]   # día, p10, p50, p90
    normal_years_with_data: int


class ForecastEvolution(_Open):
    variable: str
    valid_at: str | None = None
    models: dict[str, list[Point]]


class RecordValue(_Open):
    t: str
    v: float | None


class Record(_Open):
    label: str
    variable: str
    top: list[RecordValue]


# ------------------------------------------------------------------ avisos
class AlertRow(_Open):
    source: str
    external_id: str
    event: str | None = None
    severity: str | None = None
    level: str | None = None
    hazard: str | None = None
    sent: str | None = None
    onset: str | None = None
    expires: str | None = None
    status: str | None = None
    msg_type: str | None = None
    certainty: str | None = None
    urgency: str | None = None
    headline: str | None = None
    description: str | None = None
    instruction: str | None = None
    language: str | None = None
    sender: str | None = None
    web: str | None = None
    areas: list[dict[str, Any]]
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any]


class AlertSummary(_Open):
    by_level: dict[str, int]
    by_hazard: dict[str, int]


class Alerts(_Open):
    alerts: list[AlertRow]
    summary: AlertSummary


# ------------------------------------------------------------------ capas e ingesta
class Layer(_Open):
    id: str
    title: str
    group: str
    kind: Literal["xyz", "wms"]
    min_zoom: int
    max_zoom: int
    tile_size: int
    ttl_s: int
    attribution: str
    time: Literal["none", "date", "datetime", "frames"]
    time_step_s: int | None = None
    time_lag_s: int
    opacity: float
    default_on: bool
    plugin_id: str
    tiles: str
    frames_url: str | None = None
    default_time: str | None = None


class FrameOut(_Open):
    id: str
    time: str


class IngestOutcome(_Open):
    schema_: str = Field(alias="schema")
    read: int
    accepted: int
    updated: int
    duplicates: int
    rejected: int
    errors: list[dict[str, Any]]

    model_config = ConfigDict(extra="allow", populate_by_name=True)


def ok(model: Any, status: int = 200) -> dict:
    """`responses=` de una ruta: el cuerpo envuelto de la respuesta correcta (solo documentación)."""
    return {status: {"model": Envelope[model]}}


def raw(model: type[BaseModel], status: int = 200) -> dict:
    """Igual que `ok`, para cuerpos que no van en envelope (GeoJSON)."""
    return {status: {"model": model}}


ERRORS = {code: {"model": ErrorBody, "description": desc} for code, desc in (
    (400, "Parámetro inválido"), (401, "Sin autenticar"), (403, "Falta el scope"), (404, "No encontrado"),
    (429, "Límite de peticiones"), (503, "Fuente o almacén no disponible"))}

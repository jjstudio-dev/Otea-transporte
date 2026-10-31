"""Superficie pública del core para los plugins.

Un plugin importa **solo** de aquí; tests/test_plugin_conformance.py lo comprueba. Todo lo que no
aparece en `__all__` es interno y puede cambiar sin aviso. Este módulo sigue `CORE_API_VERSION`
(semver): añadir un nombre sube el minor; quitarlo o cambiar su contrato, el major (y lo obsoleto se
mantiene una versión minor con aviso en el log).
"""

from . import CORE_API_VERSION, timeutil
from .bus import Bus
from .cap import alert_from_cap, parse_cap_xml
from .envelope import Freshness, LicenseNotice, envelope
from .errors import ApiError, SourceUnavailable
from .freshness import warnings_for as freshness_warnings
from .layers import LayerFrame, LayerSpec
from .nearby import NearbyItem
from .paging import decode_cursor, encode_cursor
from .plugins.base import CoreContext, IngestRun, Plugin, TaskSpec
from .ratelimit import WeightedRateLimiter
from .store.base import Store
from .store.models import (
    Alert,
    Event,
    Forecast,
    IngestResult,
    Observation,
    SeriesPoint,
    TrackPoint,
    cell_key,
    station_key,
)
from .timeutil import from_epoch, iso, norm_iso, parse_iso, utcnow

__all__ = [
    "CORE_API_VERSION",
    # plugin y contexto
    "CoreContext", "IngestRun", "Plugin", "TaskSpec",
    # respuestas y errores
    "ApiError", "Freshness", "LicenseNotice", "SourceUnavailable", "envelope",
    # modelos canónicos y almacén
    "Event", "Forecast", "IngestResult", "Observation", "SeriesPoint", "Store", "TrackPoint", "cell_key",
    "station_key",
    # capas, cuotas y tiempo
    "LayerSpec", "WeightedRateLimiter", "from_epoch", "iso", "norm_iso", "parse_iso", "timeutil", "utcnow",
    # bus, paginación y frescura (core_api 1.4)
    "Bus", "decode_cursor", "encode_cursor", "freshness_warnings",
    # avisos CAP (core_api 1.8)
    "Alert", "alert_from_cap", "parse_cap_xml",
    # capas por fotogramas (core_api 1.9)
    "LayerFrame",
    # proximidad: ctx.provide("nearby", fn) devuelve NearbyItem (core_api 1.11)
    "NearbyItem",
]

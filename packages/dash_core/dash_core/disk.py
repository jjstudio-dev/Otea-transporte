"""Estado del disco de datos (E7): un único criterio para `/v1/ready`, `doctor` y el vigilante.

Umbrales por fracción **usada** (b): `warn` desde el 75 %, `act` desde el 90 % (el vigilante
aplica las reglas sacrificables de retention.yaml) y `critical` desde el 97 % o con menos de 200 MB
libres (`/v1/ready` responde 503).
"""

import shutil
from pathlib import Path

CRITICAL_USED = 0.97
CRITICAL_FREE_BYTES = 200 * 1024 * 1024


def disk_state(path: Path, *, warn_used: float = 0.75, act_used: float = 0.90) -> dict:
    path = Path(path)
    probe = next((p for p in (path, *path.parents) if p.exists()), Path.cwd())
    try:
        usage = shutil.disk_usage(probe)
    except OSError as exc:
        return {"ok": False, "state": "unknown", "error": type(exc).__name__}
    used = (usage.total - usage.free) / usage.total if usage.total else 0.0
    if used >= CRITICAL_USED or usage.free < CRITICAL_FREE_BYTES:
        state = "critical"
    elif used >= act_used:
        state = "act"
    elif used >= warn_used:
        state = "warn"
    else:
        state = "ok"
    return {"ok": state != "critical", "state": state, "used_ratio": round(used, 3),
            "free_bytes": usage.free, "total_bytes": usage.total}

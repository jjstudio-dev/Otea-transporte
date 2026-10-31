"""Ajustes y activación de plugins.

- Los valores de cada plugin se guardan en `kv` (`plugin-settings:<id>`) y se validan contra el esquema
  `settings:` de su `plugin.yaml`. El plugin los lee con `await ctx.plugin_settings()` (con los de por defecto).
- Qué plugins quiere desactivados el dueño se guarda en `<data_dir>/plugins_state.json` y se aplica al arrancar,
  junto a `DT_DISABLED_PLUGINS`. Cargar o descargar un plugin en caliente no es seguro (tareas, rutas): se reinicia.
"""

import json
from pathlib import Path
from typing import Any

from ..errors import ApiError
from .manifest import SettingSpec

KV_PREFIX = "plugin-settings:"
STATE_FILE = "plugins_state.json"


def kv_key(plugin_id: str) -> str:
    return f"{KV_PREFIX}{plugin_id}"


def defaults(specs: dict[str, SettingSpec]) -> dict[str, Any]:
    return {k: s.default for k, s in specs.items()}


def _bad(key: str, msg: str) -> ApiError:
    return ApiError(400, "INVALID_PARAMETER", f"Ajuste «{key}»: {msg}", {"setting": key})


def _number(key: str, spec: SettingSpec, v: Any, integer: bool = False) -> float | int:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise _bad(key, "tiene que ser un número")
    if integer and int(v) != v:
        raise _bad(key, "tiene que ser un número entero")
    if spec.min is not None and v < spec.min:
        raise _bad(key, f"como mínimo {spec.min:g}")
    if spec.max is not None and v > spec.max:
        raise _bad(key, f"como máximo {spec.max:g}")
    return int(v) if integer else float(v)


def validate(specs: dict[str, SettingSpec], values: dict[str, Any]) -> dict[str, Any]:
    """Valores validados (solo los que se envían). Un ajuste desconocido o fuera de rango es un 400."""
    out: dict[str, Any] = {}
    for key, v in values.items():
        spec = specs.get(key)
        if spec is None:
            raise _bad(key, "no existe en este plugin")
        if v is None:                                   # vuelve al valor por defecto
            continue
        if spec.type in ("number", "integer"):
            out[key] = _number(key, spec, v, spec.type == "integer")
        elif spec.type == "bool":
            if not isinstance(v, bool):
                raise _bad(key, "tiene que ser sí o no")
            out[key] = v
        elif spec.type == "enum":
            if v not in (spec.options or {}):
                raise _bad(key, f"valores posibles: {', '.join(spec.options or {})}")
            out[key] = v
        elif spec.type == "string":
            if not isinstance(v, str) or len(v) > (spec.max or 500) or len(v) < (spec.min or 0):
                raise _bad(key, "texto no válido")
            out[key] = v
        elif spec.type == "numbers":
            if not isinstance(v, list) or (spec.length is not None and len(v) != spec.length):
                raise _bad(key, f"tienen que ser {spec.length} números")
            nums = [_number(key, spec, x) for x in v]
            if nums != sorted(nums):
                raise _bad(key, "de menor a mayor")
            out[key] = nums
    return out


def merged(specs: dict[str, SettingSpec], saved: dict[str, Any] | None) -> dict[str, Any]:
    """Valores por defecto con lo guardado encima (lo guardado que ya no encaja en el esquema se ignora)."""
    out = defaults(specs)
    for k, v in (saved or {}).items():
        if k in specs:
            try:
                out.update(validate({k: specs[k]}, {k: v}))
            except ApiError:
                continue
    return out


# ---------------------------------------------------------------- activación deseada
def read_state(data_dir: Path) -> dict[str, Any]:
    try:
        return json.loads((Path(data_dir) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def desired_disabled(data_dir: Path) -> set[str]:
    return set(read_state(data_dir).get("disabled") or [])


def set_enabled(data_dir: Path, plugin_id: str, enabled: bool) -> set[str]:
    state = read_state(data_dir)
    disabled = set(state.get("disabled") or [])
    (disabled.discard if enabled else disabled.add)(plugin_id)
    state["disabled"] = sorted(disabled)
    path = Path(data_dir) / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(path)
    return disabled

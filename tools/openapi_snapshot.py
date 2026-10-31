"""Instantánea del contrato OpenAPI de /v1.

Uso: python tasks.py openapi   →   escribe docs/api/openapi.v1.json

La app se construye en un entorno limpio y reproducible: todos los plugins del repositorio, sin
secretos (los plugins que necesitan key quedan en needs_key y no montan rutas), red sustituida por
el modo replay y planificador apagado. tests/test_openapi_contract.py compara la app real con esta
instantánea y falla ante cualquier cambio incompatible.
"""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs" / "api" / "openapi.v1.json"
METHODS = ("get", "put", "post", "delete", "patch", "head", "options")


def build_spec() -> dict:
    from dash_core.testing import make_app, make_settings

    with tempfile.TemporaryDirectory() as tmp:
        settings = make_settings(Path(tmp), plugins_dir=ROOT / "plugins", http_replay="fixtures")
        app = make_app(settings)
        try:
            return app.openapi()
        finally:
            app.state.store.close()


def contract(spec: dict) -> dict[str, dict]:
    """Lo que una app cliente puede dar por hecho: rutas, métodos, parámetros y si son obligatorios."""
    out: dict[str, dict] = {}
    for path, item in spec.get("paths", {}).items():
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            params = {f"{p['in']}:{p['name']}": bool(p.get("required")) for p in op.get("parameters", [])}
            body = op.get("requestBody")
            if body is not None:
                params["body"] = bool(body.get("required"))
            out[f"{method.upper()} {path}"] = params
    return out


def _types(schema: dict, components: dict) -> str:
    """Tipo de un nodo del esquema como texto estable (las uniones, ordenadas)."""
    schema = _deref(schema, components)
    if "anyOf" in schema:
        return "|".join(sorted({_types(s, components) for s in schema["anyOf"]}))
    if "const" in schema or "enum" in schema:
        return schema.get("type", "enum")
    return schema.get("type", "object" if "properties" in schema else "any")


def _deref(schema: dict, components: dict) -> dict:
    while "$ref" in schema:
        schema = components.get(schema["$ref"].rsplit("/", 1)[-1], {})
    return schema


def fields(schema: dict, components: dict, prefix: str = "", depth: int = 0) -> dict[str, str]:
    """Campos de un esquema de respuesta: {"data[].name": "string", …} (hasta 8 niveles)."""
    schema = _deref(schema, components)
    out: dict[str, str] = {}
    if depth > 8:
        return out
    for alt in schema.get("anyOf", []):
        if _deref(alt, components).get("type") != "null":
            out.update(fields(alt, components, prefix, depth + 1))
    for name, sub in schema.get("properties", {}).items():
        path = f"{prefix}.{name}" if prefix else name
        out[path] = _types(sub, components)
        out.update(fields(sub, components, path, depth + 1))
    if isinstance(schema.get("items"), dict):
        out.update(fields(schema["items"], components, prefix + "[]", depth + 1))
    if isinstance(schema.get("additionalProperties"), dict):
        out.update(fields(schema["additionalProperties"], components, prefix + "{}", depth + 1))
    return out


def response_fields(spec: dict) -> dict[str, dict[str, str]]:
    """Por operación, los campos de su respuesta JSON correcta (2xx)."""
    components = spec.get("components", {}).get("schemas", {})
    out: dict[str, dict[str, str]] = {}
    for path, item in spec.get("paths", {}).items():
        for method in METHODS:
            op = item.get(method)
            if op is None:
                continue
            for code, resp in sorted(op.get("responses", {}).items()):
                body = resp.get("content", {}).get("application/json", {}).get("schema")
                if code.startswith("2") and body:
                    out[f"{method.upper()} {path}"] = fields(body, components)
                    break
    return out


def breaking_changes(old_spec: dict, new_spec: dict) -> tuple[list[str], list[str]]:
    """(cambios incompatibles, añadidos compatibles) de old_spec → new_spec, en parámetros y respuestas."""
    old, new = contract(old_spec), contract(new_spec)
    breaking, added = [], []
    old_body, new_body = response_fields(old_spec), response_fields(new_spec)
    for op, body in old_body.items():
        if op not in new:
            continue
        now = new_body.get(op, {})
        for name, kind in body.items():
            if name not in now:
                breaking.append(f"{op}: campo de respuesta {name} eliminado")
            # En una respuesta, estrechar el tipo es compatible; ampliarlo (p. ej. admitir null) no
            elif now[name] != kind and kind != "any" and not set(now[name].split("|")) <= set(kind.split("|")):
                breaking.append(f"{op}: campo de respuesta {name} cambia de tipo ({kind} → {now[name]})")
        added += [f"{op}: campo de respuesta {name} nuevo" for name in now if name not in body]
    added += [f"{op}: respuesta documentada" for op in new_body if op in old and op not in old_body]
    for op, params in old.items():
        if op not in new:
            breaking.append(f"{op}: eliminada")
            continue
        for name, required in params.items():
            if name not in new[op]:
                breaking.append(f"{op}: parámetro {name} eliminado")
            elif new[op][name] and not required:
                breaking.append(f"{op}: parámetro {name} pasa a obligatorio")
        for name, required in new[op].items():
            if name not in params:
                (breaking if required else added).append(
                    f"{op}: parámetro {name} nuevo{' y obligatorio' if required else ''}")
    added += [f"{op}: nueva" for op in new if op not in old]
    return breaking, added


def write_snapshot(spec: dict, path: Path = SNAPSHOT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    spec = build_spec()
    if SNAPSHOT.exists():
        breaking, added = breaking_changes(json.loads(SNAPSHOT.read_text(encoding="utf-8")), spec)
        for line in breaking:
            print("INCOMPATIBLE", line)
        for line in added:
            print("añadido     ", line)
        if breaking and "--force" not in sys.argv:
            print("Hay cambios incompatibles: exigen subir el major de la API (/v2) y una decisión de diseño. "
                  "Usa --force solo si es intencionado.")
            return 1
    write_snapshot(spec)
    print(f"escrito {SNAPSHOT.relative_to(ROOT)} ({len(contract(spec))} operaciones)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

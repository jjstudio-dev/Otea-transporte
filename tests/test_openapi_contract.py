"""Contrato OpenAPI de /v1: la app real frente a docs/api/openapi.v1.json."""

import importlib.util
import json

import pytest

from conftest import ROOT

_spec = importlib.util.spec_from_file_location("openapi_snapshot", ROOT / "tools" / "openapi_snapshot.py")
snap = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(snap)


@pytest.fixture(scope="module")
def current() -> dict:
    return snap.build_spec()


def test_no_breaking_changes_against_snapshot(current):
    assert snap.SNAPSHOT.exists(), "falta la instantánea: python tasks.py openapi"
    breaking, added = snap.breaking_changes(json.loads(snap.SNAPSHOT.read_text(encoding="utf-8")), current)
    assert not breaking, ("Cambios incompatibles en /v1 (exigen /v2 y una decisión de diseño):\n" + "\n".join(breaking))
    assert not added, ("La API creció: actualiza la instantánea con `python tasks.py openapi` y revisa el diff:\n"
                       + "\n".join(added))


def test_every_route_is_under_v1(current):
    assert all(path.startswith("/v1/") for path in current["paths"])


def test_breaking_change_detection():
    def spec(params, extra_path=False):
        paths = {"/v1/a": {"get": {"parameters": params}}}
        if extra_path:
            paths["/v1/b"] = {"get": {}}
        return {"paths": paths}

    opt = {"in": "query", "name": "x", "required": False}
    req = {"in": "query", "name": "x", "required": True}
    assert snap.breaking_changes(spec([opt]), spec([opt], extra_path=True)) == ([], ["GET /v1/b: nueva"])
    assert snap.breaking_changes(spec([opt]), spec([req]))[0] == ["GET /v1/a: parámetro query:x pasa a obligatorio"]
    assert snap.breaking_changes(spec([opt]), spec([]))[0] == ["GET /v1/a: parámetro query:x eliminado"]
    assert snap.breaking_changes(spec([]), spec([req]))[0] == ["GET /v1/a: parámetro query:x nuevo y obligatorio"]
    assert snap.breaking_changes(spec([]), {"paths": {}})[0] == ["GET /v1/a: eliminada"]


def test_response_field_changes():
    def spec(props):
        items = {"type": "array", "items": {"$ref": "#/components/schemas/L"}}
        body = {"content": {"application/json": {"schema": {"type": "object", "properties": {"data": items}}}}}
        return {"paths": {"/v1/a": {"get": {"responses": {"200": body}}}},
                "components": {"schemas": {"L": {"type": "object", "properties": props}}}}

    base = {"id": {"type": "string"}, "lat": {"type": "number"}}
    assert snap.breaking_changes(spec(base), spec({**base, "n": {"type": "integer"}})) == (
        [], ["GET /v1/a: campo de respuesta data[].n nuevo"])
    assert snap.breaking_changes(spec(base), spec({"id": base["id"]}))[0] == [
        "GET /v1/a: campo de respuesta data[].lat eliminado"]
    assert snap.breaking_changes(spec(base), spec({**base, "lat": {"type": "string"}}))[0] == [
        "GET /v1/a: campo de respuesta data[].lat cambia de tipo (number → string)"]
    nullable = {**base, "lat": {"anyOf": [{"type": "number"}, {"type": "null"}]}}
    assert snap.breaking_changes(spec(base), spec(nullable))[0] == [            # un cliente no espera null
        "GET /v1/a: campo de respuesta data[].lat cambia de tipo (number → null|number)"]
    assert snap.breaking_changes(spec(nullable), spec(base))[0] == []           # estrechar es compatible

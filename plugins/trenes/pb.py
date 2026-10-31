"""Decodificador mínimo de GTFS-Realtime (protobuf) a la forma del JSON de Renfe. Puro, sin E/S ni dependencias.

FGC publica solo el .pb. Se leen únicamente los campos que usa el addon (cabecera, posiciones y retrasos); el resto
de campos se saltan por su tipo de cable, así que un campo nuevo del feed no lo rompe. Las claves salen en camelCase
(`tripId`, `currentStatus`…) para que `normalize.parse_positions` y `parse_trip_updates` sirvan sin cambios.
"""

import struct
from typing import Any

_STATUS = {0: "INCOMING_AT", 1: "STOPPED_AT", 2: "IN_TRANSIT_TO"}
_RELATIONSHIP = {0: "SCHEDULED", 1: "ADDED", 2: "UNSCHEDULED", 3: "CANCELED"}


class ProtobufError(ValueError):
    pass


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if i >= len(buf) or shift > 63:
            raise ProtobufError("varint truncado")
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _fields(buf: bytes):
    """(número de campo, tipo de cable, valor): varint → int, 64 bits y 32 bits → bytes, delimitado → bytes."""
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 1:
            value, i = buf[i:i + 8], i + 8
        elif wire == 5:
            value, i = buf[i:i + 4], i + 4
        elif wire == 2:
            size, i = _varint(buf, i)
            value, i = buf[i:i + size], i + size
            if len(value) != size:
                raise ProtobufError("campo delimitado truncado")
        else:
            raise ProtobufError(f"tipo de cable {wire} no soportado")
        yield number, wire, value


def _signed(n: int) -> int:
    """int32/int64 con signo (los negativos llegan como uint64 en complemento a dos)."""
    return n - (1 << 64) if n >= 1 << 63 else n


def _text(b: bytes) -> str:
    return b.decode("utf-8", errors="replace")


def _trip(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n, _, v in _fields(buf):
        if n == 1:
            out["tripId"] = _text(v)
        elif n == 5:
            out["routeId"] = _text(v)
        elif n == 4:
            out["scheduleRelationship"] = _RELATIONSHIP.get(v, "SCHEDULED")
    return out


def _vehicle_descriptor(buf: bytes) -> dict[str, Any]:
    return {key: _text(v) for n, _, v in _fields(buf) if (key := {1: "id", 2: "label"}.get(n))}


def _position(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n, wire, v in _fields(buf):
        if wire == 5 and n in (1, 2, 3, 5):
            out[{1: "latitude", 2: "longitude", 3: "bearing", 5: "speed"}[n]] = struct.unpack("<f", v)[0]
    return out


def _vehicle(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {"currentStatus": "IN_TRANSIT_TO"}      # el valor por defecto del protocolo
    for n, _, v in _fields(buf):
        if n == 1:
            out["trip"] = _trip(v)
        elif n == 2:
            out["position"] = _position(v)
        elif n == 4:
            out["currentStatus"] = _STATUS.get(v, "IN_TRANSIT_TO")
        elif n == 5:
            out["timestamp"] = v
        elif n == 7:
            out["stopId"] = _text(v)
        elif n == 8:
            out["vehicle"] = _vehicle_descriptor(v)
    return out


def _stop_event(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n, _, v in _fields(buf):
        if n == 1:
            out["delay"] = _signed(v)
        elif n == 2:
            out["time"] = _signed(v)
    return out


def _stop_time_update(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n, _, v in _fields(buf):
        if n == 2:
            out["arrival"] = _stop_event(v)
        elif n == 3:
            out["departure"] = _stop_event(v)
        elif n == 4:
            out["stopId"] = _text(v)
    return out


def _trip_update(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {"stopTimeUpdate": []}
    for n, _, v in _fields(buf):
        if n == 1:
            out["trip"] = _trip(v)
        elif n == 2:
            out["stopTimeUpdate"].append(_stop_time_update(v))
        elif n == 5:
            out["delay"] = _signed(v)
    return out


def decode_feed(data: bytes) -> dict[str, Any]:
    """FeedMessage → {"header": {"timestamp"}, "entity": [{"id", "vehicle" | "tripUpdate"}]}."""
    doc: dict[str, Any] = {"header": {}, "entity": []}
    for n, _, v in _fields(data):
        if n == 1:
            for hn, _, hv in _fields(v):
                if hn == 3:
                    doc["header"]["timestamp"] = hv
        elif n == 2:
            ent: dict[str, Any] = {}
            for en, _, ev in _fields(v):
                if en == 1:
                    ent["id"] = _text(ev)
                elif en == 3:
                    ent["tripUpdate"] = _trip_update(ev)
                elif en == 4:
                    ent["vehicle"] = _vehicle(ev)
            doc["entity"].append(ent)
    return doc

"""Instantes canónicos: ISO 8601 UTC con 'Z' y segundos ('2026-10-19T20:00:00Z')."""

from datetime import UTC, date, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | date) -> str:
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return f"{dt.isoformat()}T00:00:00Z"


def parse_iso(value: str) -> datetime:
    """Acepta '2026-10-19', '2026-10-19T20:00', '...Z', '...+00:00', con o sin fracciones."""
    v = value.strip()
    if len(v) == 10:
        return datetime.fromisoformat(v).replace(tzinfo=UTC)
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    dt = datetime.fromisoformat(v)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def norm_iso(value: str) -> str:
    return iso(parse_iso(value))


def from_epoch(value: float, unit: str = "s") -> str:
    seconds = value / 1000 if unit == "ms" else value
    return iso(datetime.fromtimestamp(seconds, UTC))

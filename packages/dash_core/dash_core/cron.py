"""Traduce expresiones cron de 5 campos (minuto hora día mes día-semana) a los conjuntos que usa arq."""

_FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day", 1, 31), ("month", 1, 12), ("weekday", 0, 7))


def _parse_field(expr: str, lo: int, hi: int) -> set[int] | None:
    if expr == "*":
        return None
    values: set[int] = set()
    for part in expr.split(","):
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            step = int(step_s)
            if step < 1:
                raise ValueError(f"paso inválido: {step}")
        if part == "*":
            start, end = lo, hi
        elif "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
        else:
            start = int(part)
            end = hi if step > 1 else start
        if not (lo <= start <= end <= hi):
            raise ValueError(f"fuera de rango [{lo},{hi}]: {expr}")
        values.update(range(start, end + 1, step))
    return values


def parse_cron(expr: str) -> dict[str, set[int]]:
    """'*/10 * * * *' -> {'minute': {0,10,20,30,40,50}}. Los '*' se omiten (arq = cualquiera).

    Día de la semana con semántica cron estándar (0 y 7 = domingo), convertido a la de
    arq/datetime.weekday() (0 = lunes).
    """
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(f"cron de 5 campos esperado: {expr!r}")
    result: dict[str, set[int]] = {}
    for part, (name, lo, hi) in zip(parts, _FIELDS, strict=True):
        parsed = _parse_field(part, lo, hi)
        if parsed is not None:
            if name == "weekday":
                parsed = {(v - 1) % 7 for v in parsed}
            result[name] = parsed
    return result

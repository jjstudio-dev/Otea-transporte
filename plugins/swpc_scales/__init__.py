"""Escalas NOAA G/S/R de SWPC (noaa-scales.json), como series escalares.

La respuesta es un diccionario por día: "-1" (máximo de las últimas 24 h), "0" (ahora) y "1"–"3" (previsión
de hoy y de los dos días siguientes). En "0" y "-1" vienen las tres escalas; en la previsión, la G prevista y
las probabilidades (%) de S1+, R1–R2 y R3+. Las escalas van de 0 a 5; las probabilidades se guardan de 0 a 1.
"""

from dash_core.sdk import CoreContext, Plugin, SeriesPoint

SOURCE = "swpc-scales"
URL = "https://services.swpc.noaa.gov/products/noaa-scales.json"
SCALES = ("G", "S", "R")
PROBS = (("S", "Prob", "swpc.prob_s1"), ("R", "MinorProb", "swpc.prob_r1"), ("R", "MajorProb", "swpc.prob_r3"))


def _num(value) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def series_points(payload: dict) -> list[SeriesPoint]:
    """Normalización pura: noaa-scales.json -> puntos de swpc.scale_{g,s,r} y swpc.prob_*."""
    out: list[SeriesPoint] = []
    for day, item in payload.items():
        try:
            offset = int(day)
        except ValueError:
            continue
        date, time = item.get("DateStamp"), item.get("TimeStamp") or "00:00:00"
        if not date:
            continue
        observed = offset <= 0
        at = f"{date}T{time}Z" if observed else f"{date}T00:00:00Z"
        kind = "observed" if observed else "forecast"
        for scale in SCALES:
            value = _num((item.get(scale) or {}).get("Scale"))
            if value is not None:
                out.append(SeriesPoint(SOURCE, f"swpc.scale_{scale.lower()}", at, value, unit="1", kind=kind))
        if not observed:
            for scale, field, key in PROBS:
                value = _num((item.get(scale) or {}).get(field))
                if value is not None:
                    out.append(SeriesPoint(SOURCE, key, at, value / 100, unit="1", kind="forecast"))
    return out


class SwpcScalesPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("scales", self.poll, "7,37 * * * *", run_on_start=True)

    async def poll(self) -> None:
        async with self.ctx.ingest(SOURCE, "scales") as run:
            resp = await self.ctx.http.get(URL)
            run.calls += 1
            resp.raise_for_status()
            run.add(await self.ctx.store.upsert_series(series_points(resp.json())))


def create_plugin() -> Plugin:
    return SwpcScalesPlugin()

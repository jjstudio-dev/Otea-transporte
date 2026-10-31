"""Boyas NDBC: oleaje, viento y agua medidos por las boyas de NOAA.

Fuente: `latest_obs.txt` (texto en columnas, sin clave, dominio público; verificada el 29-10-2026). Una descarga
cada 30 min. `MM` es dato ausente. El rumbo del oleaje (MWD) y el del viento (WDIR) son de dónde vienen. Las boyas
son sobre todo de América: hoy no hay boyas españolas en esta fuente.
"""

from datetime import datetime

from fastapi import APIRouter

from dash_core.sdk import CoreContext, IngestResult, LicenseNotice, Plugin, envelope, iso, parse_iso, utcnow

SOURCE = "ndbc"
PRODUCT = "buoys"
URL = "https://www.ndbc.noaa.gov/data/latest_obs/latest_obs.txt"
KEY = "ndbc:boyas"
NOTICE = LicenseNotice(source=SOURCE, license="public-domain", text="NOAA National Data Buoy Center",
                       url="https://www.ndbc.noaa.gov/")
FRESH_S = 90 * 60
EXPIRED_S = 6 * 3600
COLUMNS = ("STN", "LAT", "LON", "YYYY", "MM", "DD", "hh", "mm", "WDIR", "WSPD", "GST", "WVHT", "DPD", "APD", "MWD",
           "PRES", "PTDY", "ATMP", "WTMP", "DEWP", "VIS", "TIDE")


def number(text: str) -> float | None:
    """`MM` y lo que no sea un número finito son dato ausente (null, nunca 0)."""
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value and abs(value) < 1e6 else None


def normalize(text: str) -> list[dict]:
    """Texto de `latest_obs.txt` -> boyas con oleaje medido. Sin posición o sin altura de ola, fuera."""
    out = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split()
        if len(cols) != len(COLUMNS):
            continue
        row = dict(zip(COLUMNS, cols, strict=True))
        lat, lon, wave = number(row["LAT"]), number(row["LON"]), number(row["WVHT"])
        if lat is None or lon is None or wave is None or abs(lat) > 90 or abs(lon) > 180:
            continue
        try:
            observed = datetime(int(row["YYYY"]), int(row["MM"]), int(row["DD"]), int(row["hh"]), int(row["mm"]))
        except ValueError:
            continue
        out.append({
            "id": row["STN"], "lat": lat, "lon": lon, "observed_at": iso(observed),
            "wave_height": wave, "wave_period": number(row["DPD"]) or None,   # 0 s = sin dato
            "wave_direction": number(row["MWD"]),
            "wind_speed": number(row["WSPD"]), "wind_direction": number(row["WDIR"]),
            "water_temperature": number(row["WTMP"]), "pressure_hpa": number(row["PRES"]),
            "url": f"https://www.ndbc.noaa.gov/station_page.php?station={row['STN']}",
        })
    return out


def with_age(buoys: list[dict], now: datetime) -> list[dict]:
    """Añade `status` (fresh/stale) y quita las caducadas (más de 6 h)."""
    out = []
    for b in buoys:
        age = (now - parse_iso(b["observed_at"])).total_seconds()
        if age <= EXPIRED_S:
            out.append({**b, "age_s": int(age), "status": "fresh" if age <= FRESH_S else "stale"})
    return out


class NdbcPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("buoys", self.poll, "*/30 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/boyas", summary="Oleaje, viento y agua medidos por boya, con fecha de la medición")
        async def buoys():
            saved = await ctx.store.kv_get(KEY) or {}
            rows = with_age(saved.get("buoys", []), utcnow())
            warnings = ["Medidas de boyas NOAA (sobre todo América). No apto para navegación."]
            if not rows:
                warnings.append("Sin boyas con medición de las últimas 6 horas.")
            return envelope({"buoys": rows, "fetched_at": saved.get("fetched_at")}, sources=[SOURCE],
                            license_notices=[NOTICE], warnings=warnings,
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        ctx.add_router(router)

    async def poll(self) -> None:
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            resp = await self.ctx.http.get(URL)
            run.calls += 1
            resp.raise_for_status()
            buoys = normalize(resp.text)
            await self.ctx.store.kv_set(KEY, {"fetched_at": iso(utcnow()), "buoys": buoys})
            run.add(IngestResult(read=len(buoys), accepted=len(buoys)))


def create_plugin() -> Plugin:
    return NdbcPlugin()

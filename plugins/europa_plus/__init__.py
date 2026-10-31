"""Otea Plus: Europa y, si lo eliges, el Mundo, con información más limitada que la de tus ubicaciones.

Para uso en local: no se exporta a la edición Pages. Es un complemento de lo que ya hace Otea con España y con tus
ubicaciones, no un sustituto: sin series históricas ni modelos, solo lo que cabe en una mirada.

- Catálogo de ciudades (`catalogo/ciudades.json`, de Natural Earth, dominio público; se regenera con
  `tools/plus_ciudades.py`): capitales y núcleos grandes (573 en Europa y 889 fuera; con el umbral por defecto,
  435 y 676, que se ajusta en Ajustes).
- Tiempo ahora y 3 días por ciudad: Open-Meteo con varias coordenadas por petición (verificado el 2026-10-29: la
  respuesta es una lista en el mismo orden). Cada ciudad cuenta como una llamada ponderada.
- Avisos: el feed de cada país de Meteoalarm (37 verificados). No trae polígonos, así que el aviso es del país.
"""

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, Query

from dash_core.sdk import (
    CoreContext,
    IngestResult,
    LicenseNotice,
    Plugin,
    SourceUnavailable,
    WeightedRateLimiter,
    envelope,
    iso,
    utcnow,
)

from .normalize import (
    CURRENT,
    DAILY,
    DAYS,
    FEEDS,
    attach_alerts,
    country_alerts,
    highlights,
    scope_cities,
    weather_rows,
)

SOURCE = "europa_plus"
FORECAST = "https://api.open-meteo.com/v1/forecast"
FEED = "https://feeds.meteoalarm.org/api/v1/warnings/feeds-{country}"
CATALOG = Path(__file__).parent / "catalogo" / "ciudades.json"
SOURCES = [SOURCE, "open-meteo", "meteoalarm"]
BATCH = 50                       # coordenadas por petición
NOTICES = [LicenseNotice(source="open-meteo", license="CC-BY-4.0", text="Weather data by Open-Meteo.com",
                         url="https://open-meteo.com/"),
           LicenseNotice(source="meteoalarm", license="uso libre con atribución", text="MeteoAlarm (EUMETNET)",
                         url="https://meteoalarm.org/"),
           LicenseNotice(source="natural-earth", license="dominio público", text="Natural Earth",
                         url="https://www.naturalearthdata.com/about/terms-of-use/")]


class PlusPlugin(Plugin):
    BATCH_PAUSE_S = 1.0          # pausa entre lotes: 600 llamadas/min es el límite de Open-Meteo y no hay prisa

    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self.catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        self._per_minute = WeightedRateLimiter(150, 60)
        self._per_hour = WeightedRateLimiter(1500, 3600)
        ctx.add_task("weather", self.ingest_weather, "20 * * * *", run_on_start=True)
        ctx.add_task("alerts", self.ingest_alerts, "50 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/ciudades", summary="Tiempo ahora, 3 días y aviso del país de cada ciudad del alcance elegido")
        async def cities(alcance: str | None = Query(None, pattern="^(europa|mundo)$"),
                         iso2: str | None = Query(None, min_length=2, max_length=2)):
            items, warnings = await self.items(alcance, iso2)
            return envelope(items, sources=SOURCES, license_notices=NOTICES, warnings=warnings)

        @router.get("/resumen", summary="Lo más llamativo de Europa (y del Mundo) de un vistazo")
        async def summary(alcance: str | None = Query(None, pattern="^(europa|mundo)$")):
            items, warnings = await self.items(alcance, None)
            data = {"alcance": alcance or (await ctx.plugin_settings())["alcance"], "cities": len(items),
                    "countries": len({i["iso2"] for i in items}), **highlights(items)}
            return envelope(data, sources=SOURCES, license_notices=NOTICES, warnings=warnings)

        ctx.add_router(router)

    # ------------------------------------------------------------------ utilidades
    async def _due(self, task: str, hours: int) -> bool:
        """¿Toca ya? Se guarda en kv cuándo corrió por última vez (vale entre reinicios; 2 min de margen)."""
        key = f"{SOURCE}:last-run:{task}"
        last = await self.ctx.store.kv_get(key)
        now = utcnow().timestamp()
        if last is not None and now - float(last) < hours * 3600 - 120:
            return False
        await self.ctx.store.kv_set(key, now)
        return True

    @staticmethod
    def _floors(settings: dict) -> dict:
        return {"min_pop_europa": int(settings["min_pop_europa"]), "min_pop_mundo": int(settings["min_pop_mundo"])}

    async def _snapshot(self, product: str) -> dict:
        snap = await self.ctx.store.get_snapshot(SOURCE, product, allow_expired=True)
        return (snap or {}).get("data") or {}

    # ------------------------------------------------------------------ tareas
    async def ingest_weather(self) -> None:
        settings = await self.ctx.plugin_settings()
        jobs = [("europa", int(settings["europa_every_h"]))]
        if settings["alcance"] == "mundo":
            jobs.append(("mundo", int(settings["mundo_every_h"])))
        for region, hours in jobs:
            cities = [c for c in scope_cities(self.catalog, region, **self._floors(settings)) if c["region"] == region]
            rows = await self._snapshot(f"weather:{region}")            # lo anterior queda si un lote falla
            missing = [c for c in cities if c["id"] not in rows]
            if await self._due(f"weather:{region}", hours):
                pass                                                    # toca la pasada completa
            elif missing:
                cities = missing                                        # bajaste el umbral: solo se rellenan las nuevas
            else:
                continue
            async with self.ctx.ingest(SOURCE, f"weather-{region}") as run:
                done, failed = 0, 0
                for i in range(0, len(cities), BATCH):
                    chunk = cities[i:i + BATCH]
                    try:
                        batch = await self._forecast(chunk, run)
                    except Exception as exc:  # noqa: BLE001 - un lote malo no tira los demás
                        self.ctx.log.warning("europa_plus: lote %s de %s sin datos (%s)", i // BATCH + 1, region, exc)
                        failed += len(chunk)
                        continue
                    rows.update(weather_rows(batch, chunk))
                    done += len(chunk)
                    await asyncio.sleep(self.BATCH_PAUSE_S)
                if not done:
                    raise SourceUnavailable("open-meteo", "ningún lote respondió")
                await self.ctx.store.put_snapshot(SOURCE, f"weather:{region}", rows, 12 * 3600)
                run.add(IngestResult(read=len(cities), accepted=done, rejected=failed))

    async def _forecast(self, chunk: list[dict], run) -> list:
        weight = float(len(chunk))                       # 9 variables (< 10): una llamada por coordenada
        await self._per_hour.acquire(weight)
        await self._per_minute.acquire(weight)
        resp = await self.ctx.http.get(FORECAST, params={
            "latitude": ",".join(str(c["lat"]) for c in chunk), "longitude": ",".join(str(c["lon"]) for c in chunk),
            "current": CURRENT, "daily": DAILY, "forecast_days": DAYS, "timezone": "auto", "wind_speed_unit": "ms"})
        run.calls += 1
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and data.get("error"):
            raise ValueError(str(data.get("reason")))
        return data

    async def ingest_alerts(self) -> None:
        if not await self._due("alerts", int((await self.ctx.plugin_settings())["avisos_every_h"])):
            return
        async with self.ctx.ingest(SOURCE, "alerts") as run:
            summaries = await self._snapshot("alerts")                   # lo anterior queda si un país falla
            ok, failed = 0, 0
            for iso2, slug in FEEDS.items():
                try:
                    resp = await self.ctx.http.get(FEED.format(country=slug))
                    run.calls += 1
                    resp.raise_for_status()
                    summaries[iso2] = {**country_alerts(resp.json()), "updated_at": iso(utcnow())}
                    ok += 1
                except Exception as exc:  # noqa: BLE001
                    self.ctx.log.warning("europa_plus: sin avisos de %s (%s)", slug, exc)
                    failed += 1
            if not ok:
                raise SourceUnavailable("meteoalarm", "ningún país respondió")
            await self.ctx.store.put_snapshot(SOURCE, "alerts", summaries, 6 * 3600)
            run.add(IngestResult(read=len(FEEDS), accepted=ok, rejected=failed))

    # ------------------------------------------------------------------ consulta
    async def items(self, alcance: str | None, iso2: str | None) -> tuple[list[dict], list[str]]:
        settings = await self.ctx.plugin_settings()
        alcance = alcance or settings["alcance"]
        cities = scope_cities(self.catalog, alcance, **self._floors(settings))
        if iso2:
            cities = [c for c in cities if c["iso2"] == iso2.upper()]
        rows = await self._snapshot("weather:europa")
        if alcance == "mundo":
            rows = {**rows, **await self._snapshot("weather:mundo")}
        items = attach_alerts(rows, cities, await self._snapshot("alerts"))
        warnings = []
        if not items:
            warnings.append("Aún sin datos: la primera descarga tarda un par de minutos desde el arranque")
        elif len(items) < len(cities):
            warnings.append(f"Faltan datos de {len(cities) - len(items)} ciudades (se completan en la próxima pasada)")
        return items, warnings


def create_plugin() -> Plugin:
    return PlusPlugin()

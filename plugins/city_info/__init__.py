"""Ficha de ciudad de cada ubicación: municipio, población, altitud, superficie, resumen y foto, y servicios
cercanos útiles en una emergencia (hospitales, bomberos, farmacias, desfibriladores…).

Fuentes (verificadas el 21-10-2026):
- Nominatim (OSM): geocodificación inversa del municipio, con su identificador de Wikidata. Máx. 1 petición/s.
- Wikidata (SPARQL por identificador, < 1 s): población con fecha, superficie, altitud y foto (P18).
- Wikipedia en español (REST): resumen y enlace.
- Overpass: servicios en un radio de 3–10 km. Tarda de 10 a 60 s, así que la ficha se prepara en segundo plano
  (al crear la ubicación y una vez al día para las caducadas) y se guarda 30 días en `snapshots`.
"""

import asyncio
from urllib.parse import unquote

from fastapi import APIRouter, Response

from dash_core.sdk import ApiError, CoreContext, IngestResult, LicenseNotice, Plugin, envelope, iso, utcnow

from .normalize import (
    commons_thumb_url,
    image_credit,
    overpass_query,
    place_from_nominatim,
    services,
    wikidata_facts,
    wikidata_query,
    wikipedia_summary,
)

SOURCE = "city-info"
NOMINATIM = "https://nominatim.openstreetmap.org/reverse"
WIKIDATA = "https://query.wikidata.org/sparql"
WIKIPEDIA = "https://es.wikipedia.org/api/rest_v1/page/summary/"
OVERPASS = "https://overpass-api.de/api/interpreter"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
TTL_S = 30 * 86400
RETRY_TTL_S = 86400              # ficha incompleta: se reintenta al día siguiente
IMAGE_TTL_S = 86400
NOTICES = [
    LicenseNotice(source="openstreetmap", license="ODbL 1.0",
                  text="© colaboradores de OpenStreetMap (Nominatim y Overpass)",
                  url="https://www.openstreetmap.org/copyright"),
    LicenseNotice(source="wikidata", license="CC0 1.0", text="Wikidata", url="https://www.wikidata.org/"),
    LicenseNotice(source="wikipedia", license="CC BY-SA 4.0", text="Resumen de Wikipedia en español",
                  url="https://es.wikipedia.org/"),
]


class CityInfoPlugin(Plugin):
    PAUSE_S = 1.1        # Nominatim: como mucho 1 petición por segundo

    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._busy: set[str] = set()
        ctx.add_task("refresh", self.refresh_all, "20 4 * * *", run_on_start=True)
        ctx.subscribe("location.created", self.on_location_created)
        router = APIRouter()

        @router.get("/{location_id}", summary="Ficha de ciudad de una ubicación")
        async def sheet(location_id: str):
            loc = await self._location(location_id)
            snap = await ctx.store.get_snapshot(SOURCE, loc["id"], allow_expired=True)
            data = snap["data"] if snap else {"status": "pending", "location_id": loc["id"]}
            if snap:
                data = {**data, "status": "ready", "fetched_at": snap.get("fetched_at"),
                        "expires_at": snap.get("expires_at")}
            return envelope(data, sources=[SOURCE], license_notices=NOTICES)

        @router.get("/{location_id}/image", summary="Foto del municipio (miniatura de Wikimedia Commons)")
        async def image(location_id: str):
            loc = await self._location(location_id)
            snap = await ctx.store.get_snapshot(SOURCE, loc["id"], allow_expired=True)
            file = ((snap or {}).get("data") or {}).get("place", {}).get("image_file")
            if not file:
                raise ApiError(404, "NOT_FOUND", "Esta ubicación no tiene foto")
            key = f"city-info:image:{file}"
            cached = ctx.cache.get(key) if ctx.cache else None
            if cached is None:
                resp = await ctx.http.get(commons_thumb_url(file))
                if resp.status_code != 200 or not resp.headers.get("content-type", "").startswith("image/"):
                    raise ApiError(502, "SOURCE_UNAVAILABLE", "Wikimedia Commons no devolvió la imagen")
                cached = (resp.content, resp.headers["content-type"].split(";")[0])
                if ctx.cache:
                    ctx.cache.set(key, cached, IMAGE_TTL_S)
            return Response(cached[0], media_type=cached[1], headers={"Cache-Control": "private, max-age=604800"})

        ctx.add_router(router)

    async def _location(self, location_id: str) -> dict:
        loc = await self.ctx.store.get_location(location_id)
        if loc is None:
            raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
        return loc

    async def on_location_created(self, loc: dict) -> None:
        await self.build(loc)

    async def refresh_all(self) -> None:
        for loc in await self.ctx.store.list_locations():
            if await self.ctx.store.get_snapshot(SOURCE, loc["id"]) is None:     # sin ficha o caducada
                await self.build(loc)

    async def _json(self, method: str, url: str, run, **kwargs) -> dict:
        resp = await self.ctx.http.request(method, url, **kwargs)
        run.calls += 1
        if resp.status_code == 403 and "wiki" in url:
            raise PermissionError("Wikimedia rechaza el User-Agent: configura DT_CONTACT con tu correo o una URL")
        resp.raise_for_status()
        return resp.json()

    async def build(self, loc: dict) -> None:
        if loc["id"] in self._busy:
            return
        self._busy.add(loc["id"])
        try:
            async with self.ctx.ingest(SOURCE, "sheet") as run:
                errors: dict[str, str] = {}
                lang = {"Accept-Language": "es"}
                place = place_from_nominatim(await self._json(
                    "GET", NOMINATIM, run, headers=lang,
                    params={"lat": loc["lat"], "lon": loc["lon"], "zoom": 10, "format": "jsonv2", "extratags": 1}))
                await asyncio.sleep(self.PAUSE_S)
                if place["wikidata"]:
                    try:
                        facts = wikidata_facts(await self._json(
                            "GET", WIKIDATA, run, params={"query": wikidata_query(place["wikidata"])},
                            headers={"Accept": "application/sparql-results+json"}))
                        # Wikidata manda en lo que trae con fecha; OSM rellena lo que falte
                        place.update({k: v for k, v in facts.items() if v is not None})
                    except Exception as exc:  # noqa: BLE001 - una parte que falla no tumba la ficha
                        errors["wikidata"] = f"{type(exc).__name__}: {exc}"
                if place.get("image_file"):
                    try:
                        title = "File:" + unquote(place["image_file"])
                        place["image_credit"] = image_credit(await self._json(
                            "GET", COMMONS_API, run, params={
                                "action": "query", "titles": title, "prop": "imageinfo", "iiprop": "extmetadata",
                                "iiextmetadatafilter": "LicenseShortName|Artist|LicenseUrl", "format": "json",
                                "formatversion": "2"}), title[5:].replace(" ", "_"))
                    except Exception as exc:  # noqa: BLE001
                        errors["commons"] = f"{type(exc).__name__}: {exc}"
                    if not place.get("image_credit"):
                        place["image_file"] = None      # sin autor ni licencia no se puede mostrar
                summary = None
                if place["wikipedia_title"]:
                    try:
                        summary = wikipedia_summary(await self._json(
                            "GET", WIKIPEDIA + place["wikipedia_title"].replace(" ", "_"), run))
                    except Exception as exc:  # noqa: BLE001
                        errors["wikipedia"] = f"{type(exc).__name__}: {exc}"
                nearby = None
                try:
                    nearby = services(await self._json("POST", OVERPASS, run,
                                                       data={"data": overpass_query(loc["lat"], loc["lon"])},
                                                       timeout=75.0), loc["lat"], loc["lon"])
                except Exception as exc:  # noqa: BLE001
                    errors["overpass"] = f"{type(exc).__name__}: {exc}"
                sheet = {"location_id": loc["id"], "place": place, "wikipedia": summary, "services": nearby,
                         "errors": errors, "built_at": iso(utcnow())}
                await self.ctx.store.put_snapshot(SOURCE, loc["id"], sheet, ttl_s=RETRY_TTL_S if errors else TTL_S)
                run.add(IngestResult(read=1, accepted=1))
        finally:
            self._busy.discard(loc["id"])


def create_plugin() -> Plugin:
    return CityInfoPlugin()


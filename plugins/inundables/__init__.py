"""Inundables: ¿está cada ubicación en zona inundable? Capas del SNCZI y regla compuesta con los avisos de crecida.

Fuente: Sistema Nacional de Cartografía de Zonas Inundables (MITECO), GeoServer `gis.miteco.gob.es` (verificado el
21-10-2026: el antiguo `wms.mapama.gob.es` ya no responde). Láminas de inundación de 10, 100 y 500 años de periodo
de retorno y Áreas de Riesgo Potencial Significativo (ARPSI). Para cada ubicación se pregunta con GetFeatureInfo
si el punto cae dentro de cada lámina y si la de 100 años está a menos de ~500 m (al crearla y cada semana: la
cartografía cambia poco).

Regla compuesta: si hay un aviso de crecida o lluvia vigente para una ubicación que está en zona inundable,
«Lo importante cerca» lo destaca un nivel por encima. Las láminas son estudios oficiales, no una previsión.
"""

from fastapi import APIRouter

from dash_core.sdk import ApiError, CoreContext, IngestResult, LicenseNotice, NearbyItem, Plugin, envelope, iso, utcnow

from .normalize import LAYERS, LEVEL_UP, gfi_params, parse_gfi, status_text

SOURCE = "inundables"
PRODUCT = "zonas"
WMS = "https://gis.miteco.gob.es/geoserver/agua/{layer}/wms"
SNAPSHOT_TTL_S = 90 * 86400
NEAR_BUFFER_PX = 25          # con un bbox de ±0,01° y 101 px, 25 px ≈ 500 m
NOTICE = LicenseNotice(source=SOURCE, license="CC BY 4.0 (IDE del MITECO)",
                       text="Sistema Nacional de Cartografía de Zonas Inundables (SNCZI) · MITECO",
                       url="https://www.miteco.gob.es/es/agua/temas/gestion-de-los-riesgos-de-inundacion/snczi.html")


class InundablesPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("zonas", self.check_all, "40 4 * * 1", run_on_start=True)
        ctx.subscribe("location.created", self.on_location_created)
        ctx.provide("nearby", self.nearby)
        router = APIRouter()

        @router.get("/{location_id}", summary="Zonas inundables (10, 100 y 500 años) en una ubicación")
        async def status(location_id: str):
            loc = await ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            snap = await ctx.store.get_snapshot(SOURCE, loc["id"], allow_expired=True)
            data = snap["data"] if snap else {"status": "pending", "location_id": loc["id"]}
            return envelope(data, sources=[SOURCE], license_notices=[NOTICE])

        ctx.add_router(router)

    async def _gfi(self, layer: str, lat: float, lon: float, buffer_px: int, run) -> dict:
        resp = await self.ctx.http.get(WMS.format(layer=layer), params=gfi_params(layer, lat, lon, buffer_px))
        run.calls += 1
        resp.raise_for_status()
        return parse_gfi(resp.json())

    async def check(self, loc: dict, run) -> dict:
        zones = {}
        for period, layer in LAYERS.items():
            zones[period] = await self._gfi(layer, loc["lat"], loc["lon"], 0, run)
        near = await self._gfi(LAYERS["T100"], loc["lat"], loc["lon"], NEAR_BUFFER_PX, run)
        data = {"status": "ok", "location_id": loc["id"], "checked_at": iso(utcnow()),
                "in_zone": {p: z["in_zone"] for p, z in zones.items()},
                "near_t100_500m": near["in_zone"],
                "zone": next((z["zone"] for z in zones.values() if z["zone"]), near["zone"]),
                "info_url": next((z["info_url"] for z in zones.values() if z["info_url"]), near["info_url"]),
                "document": next((z["document"] for z in zones.values() if z["document"]), near["document"])}
        data["summary"] = status_text(data)
        await self.ctx.store.put_snapshot(SOURCE, loc["id"], data, SNAPSHOT_TTL_S)
        return data

    async def on_location_created(self, loc: dict) -> None:
        async with self.ctx.ingest(SOURCE, PRODUCT, trigger="location") as run:
            await self.check(loc, run)
            run.add(IngestResult(read=1, accepted=1))

    async def check_all(self) -> None:
        locs = await self.ctx.store.list_locations()
        if not locs:
            return
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            for loc in locs:
                await self.check(loc, run)
                run.add(IngestResult(read=1, accepted=1))

    async def nearby(self, locations: list[dict], radius_km: float | None = None) -> list[NearbyItem]:
        """Regla compuesta: aviso de crecida o lluvia vigente + ubicación en zona inundable → un nivel más."""
        out = []
        now = iso(utcnow())
        alerts = [a for a in await self.ctx.store.query_alerts(active_at=now) if a.get("hazard") in ("flood", "rain")]
        for loc in locations:
            snap = await self.ctx.store.get_snapshot(SOURCE, loc["id"], allow_expired=True)
            info = (snap or {}).get("data") or {}
            inside = info.get("in_zone") or {}
            period = next((p for p in ("T10", "T100", "T500") if inside.get(p)), None)
            if period is None:
                continue
            mine = [a for a in alerts if any((ar.get("geocodes") or {}).get("location_id") == loc["id"]
                                             for ar in a.get("areas") or [])]
            levels = [a.get("level") for a in mine if a.get("level") in LEVEL_UP]
            if not levels:
                continue
            worst = max(levels, key=list(LEVEL_UP).index)
            out.append(NearbyItem(
                kind="flood_zone",
                title=f"{loc['name']} está en zona inundable ({period[1:]} años) y hay aviso de crecida",
                level=LEVEL_UP[worst], family="agua", detail=f"{len(mine)} aviso(s) vigente(s) cerca: "
                f"{', '.join(sorted({a.get('event') or '' for a in mine}))}", location_id=loc["id"],
                lat=loc["lat"], lon=loc["lon"], observed_at=now, url=info.get("info_url"),
                id=f"inundables:{loc['id']}"))
        return out


def create_plugin() -> Plugin:
    return InundablesPlugin()

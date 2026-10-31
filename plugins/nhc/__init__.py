"""NOAA NHC: ciclones tropicales activos con su cono de previsión, su trayectoria y el acercamiento a tus ubicaciones.

CurrentStorms.json cada 30 min. Por cada ciclón, los KMZ del cono y de la trayectoria del aviso en vigor (solo se
descargan cuando cambia el aviso). Si una ubicación cae dentro del cono se crea un aviso derivado en /v1/alerts,
marcado como cálculo de Otea: no sustituye a los avisos oficiales.
"""

from datetime import timedelta

from fastapi import APIRouter

from dash_core.sdk import Alert, ApiError, CoreContext, LicenseNotice, Plugin, envelope, iso, utcnow

from .normalize import SOURCE, approach, parse_cone, parse_track, storm_event

URL = "https://www.nhc.noaa.gov/CurrentStorms.json"
NOTICE = LicenseNotice(source=SOURCE, license="dominio público (NOAA)", text="NOAA National Hurricane Center",
                       url="https://www.nhc.noaa.gov/")
SEVERITY = {"HU": ("severe", "orange"), "TS": ("moderate", "yellow"), "STS": ("moderate", "yellow")}
ACTIVE_HOURS = 12      # un ciclón sin actualizar en este tiempo ya no está en CurrentStorms


class NhcPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._kmz: dict[str, object] = {}         # URL del KMZ (lleva el nº de aviso) -> cono o trayectoria
        ctx.add_task("active", self.poll, "*/30 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/approach", summary="Acercamiento previsto de los ciclones activos a una ubicación")
        async def approach_route(location_id: str):
            loc = await ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            rows = [self.approach_row(e, loc) for e in await self.active_storms()]
            rows = sorted([r for r in rows if r], key=lambda r: r["closest"]["distance_km"])
            return envelope(rows, sources=[SOURCE], license_notices=[NOTICE], total_count=len(rows))

        ctx.add_router(router)

    async def _kmz_geometry(self, url: str | None, parse, run):
        if not url:
            return None
        if url not in self._kmz:
            resp = await self.ctx.http.get(url)
            run.calls += 1
            if resp.status_code == 404:          # el NHC a veces publica el JSON antes que el KMZ
                return None
            resp.raise_for_status()
            self._kmz[url] = parse(resp.content)
        return self._kmz[url]

    async def poll(self) -> None:
        async with self.ctx.ingest(SOURCE, "active") as run:
            resp = await self.ctx.http.get(URL)
            run.calls += 1
            resp.raise_for_status()
            events, used = [], set()
            for item in resp.json().get("activeStorms", []):
                cone_url = (item.get("trackCone") or {}).get("kmzFile")
                track_url = (item.get("forecastTrack") or {}).get("kmzFile")
                used |= {cone_url, track_url}
                events.append(storm_event(item, await self._kmz_geometry(cone_url, parse_cone, run),
                                          await self._kmz_geometry(track_url, parse_track, run)))
            self._kmz = {k: v for k, v in self._kmz.items() if k in used}
            run.add(await self.ctx.store.upsert_events(events))
        await self.update_alerts()

    async def active_storms(self) -> list[dict]:
        since = iso(utcnow() - timedelta(hours=ACTIVE_HOURS))
        rows = await self.ctx.store.query_events(sources=[SOURCE], types=["tropical_cyclone"], limit=50)
        return [r for r in rows if (r.get("updated_at") or r["started_at"]) >= since]

    @staticmethod
    def approach_row(storm: dict, loc: dict) -> dict | None:
        props = storm.get("properties") or {}
        found = approach(props.get("track") or [], props.get("cone"), loc["lat"], loc["lon"])
        if found is None:
            return None
        near = found["distance_km"] <= loc["watch_radius_km"]
        return {"storm": storm["external_id"], "title": storm["title"], "classification": props.get("classification"),
                "advisory": props.get("advisory"), "inside_cone": found["inside_cone"], "now_km": found["now_km"],
                "closest": {k: found[k] for k in ("distance_km", "at", "lat", "lon")},
                "eta": found["at"] if near else None, "within_watch_radius": near,
                "track": props.get("track"), "cone": props.get("cone")}

    async def update_alerts(self) -> None:
        """Avisos derivados: una ubicación dentro del cono. Los que ya no aplican se retiran."""
        storms, keep, alerts = await self.active_storms(), [], []
        for loc in await self.ctx.store.list_locations():
            for storm in storms:
                row = self.approach_row(storm, loc)
                if not row or not row["inside_cone"]:
                    continue
                code = (storm.get("properties") or {}).get("code")
                severity, level = SEVERITY.get(code, ("minor", "yellow"))
                track = row["track"]
                ext = f"{storm['external_id']}:{loc['id']}"
                keep.append(ext)
                alerts.append(Alert(
                    SOURCE, ext, "Ciclón tropical: ubicación dentro del cono de previsión", severity,
                    storm.get("updated_at") or storm["started_at"], track[-1]["t"], onset=row["closest"]["at"],
                    certainty="possible", urgency="future", level=level, hazard="tropical-cyclone",
                    headline=f"{storm['title']}: {loc['name']} está dentro del cono de previsión del NHC",
                    description=(f"Paso más cercano previsto a {row['closest']['distance_km']:.0f} km el "
                                 f"{row['closest']['at']} (aviso {row['advisory']}). El cono indica por dónde puede "
                                 "pasar el centro; los efectos pueden llegar mucho más lejos."),
                    instruction="Sigue los avisos oficiales de tu servicio meteorológico.", language="es",
                    sender="Otea (cálculo con el cono del NHC; no es un aviso oficial)",
                    web=storm.get("url"), areas=[{"name": loc["name"], "geocodes": {"location_id": loc["id"]}}],
                    properties={"derived": True, "storm": storm["external_id"], "closest": row["closest"]}))
        if alerts:
            await self.ctx.store.upsert_alerts(alerts)
        await self.ctx.store.supersede_alerts(SOURCE, keep=keep)


def create_plugin() -> Plugin:
    return NhcPlugin()

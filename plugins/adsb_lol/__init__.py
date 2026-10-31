"""Aviones en vivo sobre España y entorno (adsb.lol), historial de posiciones y métricas de actividad.

api.adsb.lol limita por IP (el 21-10-2026: 500 peticiones al día). El sondeo se programa cada minuto, pero solo
pregunta cuando el cupo lo permite: el intervalo se recalcula con las cabeceras de cada respuesta y, tras un
429, se espera a que se reponga (quota.py). El estado se guarda en kv para que un reinicio no gaste cupo.
"""

from datetime import timedelta

import httpx
from fastapi import APIRouter

from dash_core.sdk import ApiError, CoreContext, LicenseNotice, Plugin, SeriesPoint, envelope, iso, utcnow

from .normalize import in_box, normalize_aircraft, track_points
from .quota import blocked_for, daily_limit, next_interval

SOURCE = "adsb.lol"
# Círculos (lat, lon, radio en millas náuticas; máx. 250) que cubren el nivel 1 del b
CIRCLES = [(40.3, -4.0, 250), (38.8, 2.0, 200), (36.2, -6.5, 150), (28.4, -15.9, 200)]
REGIONS = {
    "es-peninsula": (-10.5, 35.0, 5.0, 44.5),
    "es-canarias": (-18.5, 27.3, -13.0, 29.6),
    "estrecho": (-6.5, 35.6, -4.8, 36.3),
}
QUOTA_KV = "adsb-lol:quota"
NOTICE = LicenseNotice(source=SOURCE, license="ODbL", text="Aircraft data: adsb.lol (ODbL)", url="https://adsb.lol/")


class AdsbLolPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._quota: dict | None = None
        ctx.add_task("poll", self.poll, "* * * * *", run_on_start=True)
        # La purga de estelas la hace el core (tarea core.retention, retention.yaml: track_points)
        ctx.add_router(self._router())

    async def _save_quota(self, **state) -> None:
        self._quota = state
        await self.ctx.store.kv_set(QUOTA_KV, state)

    async def poll(self) -> None:
        clock = utcnow()
        if self._quota is None:
            self._quota = await self.ctx.store.kv_get(QUOTA_KV) or {}
        if clock.timestamp() < self._quota.get("next_at", 0):
            return      # aún no toca (ritmo del cupo o cupo agotado): ni petición ni registro
        now = iso(clock)
        seen: dict[str, dict] = {}
        headers = {}
        async with self.ctx.ingest(SOURCE, "positions") as run:
            for lat, lon, radius in CIRCLES:
                resp = await self.ctx.http.get(f"https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}")
                run.calls += 1
                headers = resp.headers
                if resp.status_code == 429:
                    wait = blocked_for(resp.headers)
                    limit = daily_limit(resp.headers.get("x-ratelimit-limit"))
                    resume = iso(clock + timedelta(seconds=wait))
                    await self._save_quota(next_at=clock.timestamp() + wait, blocked=True, resume_at=resume,
                                           limit=limit, remaining=0, interval_s=wait)
                    raise RuntimeError(f"adsb.lol: cupo agotado ({limit or '?'} peticiones/día por IP); "
                                       f"se reanuda hacia {resume[11:16]} UTC")
                resp.raise_for_status()
                for item in normalize_aircraft(resp.json()):
                    prev = seen.get(item["id"])
                    if prev is None or (item["seen_pos_s"] or 99) < (prev["seen_pos_s"] or 99):
                        seen[item["id"]] = item
            items = list(seen.values())
            interval = next_interval(headers, len(CIRCLES))
            remaining = headers.get("x-ratelimit-remaining")
            await self._save_quota(next_at=clock.timestamp() + interval, blocked=False, resume_at=None,
                                   limit=daily_limit(headers.get("x-ratelimit-limit")), interval_s=interval,
                                   remaining=int(remaining) if remaining and remaining.isdigit() else None)
            # Las posiciones siguen en el mapa hasta el siguiente sondeo permitido
            self.ctx.cache.set("tracks:aircraft", {"updated_at": now, "items": items, "sources": [SOURCE]},
                               max(180, interval + 120))
            labels = {("aircraft", i["id"]): {"label": i["label"], "source": SOURCE, "properties": {
                k: i[k] for k in ("callsign", "type", "registration", "category", "military") if i.get(k) is not None}}
                for i in items}
            run.add(await self.ctx.store.add_track_points(track_points(items, now), labels))
            await self.ctx.store.upsert_series(self._metrics(items, now))

    @staticmethod
    def _metrics(items: list[dict], at: str) -> list[SeriesPoint]:
        """Métricas de actividad (b): base de gráficas y del detector de anomalías."""
        points = []
        for region, box in REGIONS.items():
            inside = [i for i in items if in_box(i, box)]
            airborne = [i for i in inside if not i["on_ground"]]
            for key, value in (("aircraft.count", len(airborne)),
                               ("aircraft.military", sum(1 for i in airborne if i["military"])),
                               ("aircraft.gnss_degraded", sum(1 for i in airborne if i["gnss_degraded"])),
                               ("aircraft.emergency", sum(1 for i in inside if i["emergency"]))):
                points.append(SeriesPoint(SOURCE, key, at, float(value), region=region, unit="count", kind="derived"))
        return points

    async def route(self, callsign: str) -> dict | None:
        """Ruta origen→destino desde adsbdb. Sus términos prohíben almacenar rutas: solo caché en memoria."""
        if not (callsign.isascii() and callsign.isalnum() and len(callsign) <= 10):
            return None
        key = f"adsbdb:route:{callsign}"
        cached = self.ctx.cache.get(key)
        if cached is not None:
            return cached or None
        try:
            resp = await self.ctx.http.get(f"https://api.adsbdb.com/v0/callsign/{callsign}")
            data = resp.json().get("response") if resp.status_code == 200 else None
            route = data.get("flightroute") if isinstance(data, dict) else None
        except (httpx.HTTPError, ValueError):
            route = None
        self.ctx.cache.set(key, route or {}, 3600)
        return route

    def _router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/quota", summary="Cupo de api.adsb.lol y ritmo de sondeo")
        async def quota():
            state = self._quota if self._quota is not None else (await self.ctx.store.kv_get(QUOTA_KV) or {})
            return envelope(state, license_notices=[NOTICE])

        @router.get("/aircraft/{hexid}", summary="Ficha de un avión: estado actual, ruta y estela reciente")
        async def aircraft(hexid: str):
            hexid = hexid.lower()
            if not (len(hexid) <= 8 and all(c in "0123456789abcdef~" for c in hexid)):
                raise ApiError(400, "INVALID_PARAMETER", "Código ICAO hex inválido")
            live = next((i for i in (self.ctx.cache.get("tracks:aircraft") or {}).get("items", [])
                         if i["id"] == hexid), None)
            meta = await self.ctx.store.get_track("aircraft", hexid)
            callsign = (live or {}).get("callsign") or ((meta or {}).get("properties") or {}).get("callsign")
            route = await self.route(callsign) if callsign else None
            notices = [NOTICE] + ([LicenseNotice(source="adsbdb", license="adsbdb terms",
                                                 text="Route data: adsbdb.com", url="https://www.adsbdb.com/")]
                                  if route else [])
            return envelope({"live": live, "track": meta, "route": route}, license_notices=notices)

        return router


def create_plugin() -> Plugin:
    return AdsbLolPlugin()

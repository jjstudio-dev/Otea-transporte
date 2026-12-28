"""Vigilancia aérea: emergencias, interferencia GNSS, picos militares, aviones que dan vueltas y vuelos bajos.

No descarga nada: analiza la lista de aviones en vivo (`tracks:aircraft`) cada vez que termina una ingesta de
una fuente de aviones (adsb-lol hoy). Guarda lo relevante como eventos (mapa, Riesgos, historial) y crea avisos
derivados en /v1/alerts para tus ubicaciones. Los vuelos bajos cerca de una ubicación se clasifican (agrícola o
extinción, helicóptero, vuelo bajo, pasadas paralelas…) y se pueden comparar con la lluvia de tu historial.
"""

import time
from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import APIRouter, Query

from dash_core.sdk import Alert, ApiError, CoreContext, Event, Plugin, envelope, iso, utcnow

from .analyze import History, classify, emergencies, gnss_cells, km, loitering, military_surge

SOURCE = "air-watch"
AIR_SOURCES = {"adsb.lol", "airplanes.live", "local-adsb"}
REGIONS = {"es-peninsula": (-10.5, 35.0, 5.0, 44.5), "es-canarias": (-18.5, 27.3, -13.0, 29.6)}
LOW_FLIGHT_RADIUS_KM = 100      # vuelos bajos: solo los cercanos a una ubicación
LOCATIONS_TTL_S = 300


class AirWatchPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self.history = History()
        self.state: dict = {"updated_at": None, "emergencies": [], "gnss": [], "loitering": [], "military": {}}
        self._locs: tuple[float, list[dict]] | None = None     # None = aún sin leer
        ctx.subscribe("ingest.finished", self.on_ingest)
        ctx.add_router(self._router())

    async def _locations(self) -> list[dict]:
        if self._locs is None or time.monotonic() - self._locs[0] > LOCATIONS_TTL_S:
            self._locs = (time.monotonic(), await self.ctx.store.list_locations())
        return self._locs[1]

    async def on_ingest(self, payload: dict) -> None:
        if payload.get("source") not in AIR_SOURCES or payload.get("status") == "failed":
            return
        live = self.ctx.cache.get("tracks:aircraft") if self.ctx.cache else None
        if live and live.get("items") and live.get("updated_at"):
            await self.analyze(live["items"], live["updated_at"])

    # ------------------------------------------------------------------ análisis de una pasada
    async def analyze(self, items: list[dict], at: str) -> None:
        self.history.update(items, at)
        locs = await self._locations()
        events: list[Event] = []
        alerts: list[Alert] = []
        day = at[:10]
        expires = iso(utcnow() + timedelta(minutes=45))

        def near(lat: float, lon: float, limit: float | None = None) -> list[tuple[dict, float]]:
            out = [(loc, km(lat, lon, loc["lat"], loc["lon"])) for loc in locs]
            return sorted([(loc, d) for loc, d in out if d <= (limit or loc["watch_radius_km"])], key=lambda x: x[1])

        # 1. Emergencias (squawk 7500/7600/7700)
        emerg = emergencies(items)
        for e in emerg:
            ext = f"{e['id']}:{e['code'] or 'emg'}:{day}"
            events.append(Event(SOURCE, ext, "aircraft_emergency", at, lat=e["lat"], lon=e["lon"], origin="derived",
                                title=f"{e['label']}: {e['reason']}", updated_at=at, properties={
                                    "hex": e["id"], "callsign": e.get("callsign"), "type": e.get("type"),
                                    "squawk": e.get("squawk"), "alt_m": e.get("alt_m"), "reason": e["reason"]}))
            for loc, dist in near(e["lat"], e["lon"])[:1]:
                alerts.append(self._alert(f"emg:{ext}", "Avión en emergencia", e["severity"], e["level"], at, expires,
                                          f"{e['label']} declara {e['reason']} a {dist:.0f} km de {loc['name']}",
                                          "aviation", e["lat"], e["lon"]))

        # 2. Interferencia GNSS
        cells = gnss_cells(items)
        for c in cells:
            ext = f"{c['cell']}:{at[:13]}"
            events.append(Event(SOURCE, ext, "gnss_interference", at, lat=c["lat"], lon=c["lon"], origin="derived",
                                magnitude=c["ratio"], magnitude_unit="1", updated_at=at,
                                title=f"Posible interferencia GPS: {c['degraded']} de {c['total']} aviones",
                                properties=c))
            for loc, dist in near(c["lat"], c["lon"])[:1]:
                alerts.append(self._alert(f"gnss:{ext}", "Posible interferencia de GPS", "minor", "yellow", at,
                                          expires, f"{c['degraded']} de {c['total']} aviones con la posición GPS "
                                          f"degradada a {dist:.0f} km de {loc['name']}", "gnss", c["lat"], c["lon"]))

        # 3. Picos militares por región (frente a la mediana de esa hora en las últimas 4 semanas)
        military = {}
        start = iso(utcnow() - timedelta(days=28))
        for region, (w, s, e_, n) in REGIONS.items():
            count = sum(1 for i in items if i.get("military") and not i.get("on_ground")
                        and s <= i["lat"] <= n and w <= i["lon"] <= e_)
            rows = await self.ctx.store.scalar_series("aircraft.military", region=region, start=start)
            baseline = [r["v"] for r in rows if r.get("v") is not None and r["t"][11:13] == at[11:13]
                        and r["t"] < at[:13]]
            result = military_surge(count, baseline)
            military[region] = result or {"count": count, "median": None, "samples": len(baseline), "surge": False}
            if result and result["surge"] and any(s <= loc["lat"] <= n and w <= loc["lon"] <= e_ for loc in locs):
                alerts.append(self._alert(f"mil:{region}:{at[:13]}", "Actividad militar inusual", "minor", "yellow",
                                          at, expires, f"{count} aviones militares en vuelo ({region}); lo normal a "
                                          f"esta hora son {result['median']:.0f}", "aviation", None, None))

        # 4. Aviones que dan vueltas y 5. vuelos bajos cerca de una ubicación
        loiter_now, low_now = [], []
        for hexid, pts in self.history.points.items():
            item = self.history.meta.get(hexid)
            if not item or not pts or pts[-1]["t"] < self._ts(at) - 1:
                continue        # ya no está en la pasada actual
            points = list(pts)
            loit = loitering(points)
            if loit:
                ext = f"{hexid}:{day}"
                loiter_now.append({**loit, "hex": hexid, "label": item["label"], "type": item.get("type")})
                events.append(Event(SOURCE, ext, "aircraft_loitering", at, lat=loit["lat"], lon=loit["lon"],
                                    origin="derived", updated_at=at, title=f"{item['label']} lleva "
                                    f"{loit['minutes']} min dando vueltas", properties={**loit, "hex": hexid,
                                    "callsign": item.get("callsign"), "type": item.get("type"),
                                    "registration": item.get("registration"), "military": item.get("military")}))
            close = near(item["lat"], item["lon"], LOW_FLIGHT_RADIUS_KM)
            if not close:
                continue
            loc, dist = close[0]
            cls = classify(item, points, loc.get("elevation_m"))
            if cls["low"] or cls["role"] in ("agrícola o extinción", "helicóptero", "pasadas paralelas"):
                low_now.append({"hex": hexid, "label": item["label"], **cls})
                events.append(Event(SOURCE, f"{hexid}:{day}:{loc['id']}", "low_flight", at, lat=item["lat"],
                                    lon=item["lon"], origin="derived", updated_at=at,
                                    title=f"{item['label']} · {cls['role']}", properties={
                                        **cls, "hex": hexid, "callsign": item.get("callsign"), "type": item.get("type"),
                                        "registration": item.get("registration"), "category": item.get("category"),
                                        "location_id": loc["id"], "distance_km": round(dist, 1),
                                        "points": len(points), "speed_ms": item.get("speed_ms")}))

        if events:
            await self.ctx.store.upsert_events(events)
        if alerts:
            await self.ctx.store.upsert_alerts(alerts)
        await self.ctx.store.supersede_alerts(SOURCE, keep=[a.external_id for a in alerts])
        self.state = {"updated_at": at, "aircraft": len(items), "emergencies": emerg, "gnss": cells,
                      "loitering": loiter_now, "low_flights": low_now, "military": military}

    @staticmethod
    def _ts(at: str) -> float:
        from .analyze import _ts
        return _ts(at)

    @staticmethod
    def _alert(ext: str, event: str, severity: str, level: str, sent: str, expires: str, headline: str,
               hazard: str, lat: float | None, lon: float | None) -> Alert:
        geometry = {"type": "Point", "coordinates": [lon, lat]} if lat is not None else None
        return Alert(SOURCE, ext, event, severity, sent, expires, level=level, hazard=hazard, headline=headline,
                     language="es", sender="Otea (cálculo con datos ADS-B; no es un aviso oficial)",
                     certainty="possible", urgency="immediate", geometry=geometry,
                     properties={"derived": True})

    # ------------------------------------------------------------------ rutas
    def _router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/status", summary="Situación aérea actual: emergencias, GPS, militares, vueltas y vuelos bajos")
        async def status():
            quota = await self.ctx.store.kv_get("adsb-lol:quota") or {}
            return envelope({**self.state, "sampling_s": quota.get("interval_s"),
                             "quota_blocked_until": quota.get("resume_at") if quota.get("blocked") else None},
                            sources=[SOURCE])

        @router.get("/flights", summary="Vuelos bajos y de trabajo aéreo cerca de una ubicación, con la lluvia diaria")
        async def flights(location_id: str, days: int = Query(30, ge=1, le=365)):
            loc = await self.ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            start = iso(utcnow() - timedelta(days=days))
            rows = await self.ctx.store.query_events(types=["low_flight"], sources=[SOURCE], start=start,
                                                     near=(loc["lat"], loc["lon"], LOW_FLIGHT_RADIUS_KM), limit=5000)
            per_day: dict[str, Counter] = defaultdict(Counter)
            for r in rows:
                per_day[r["started_at"][:10]][(r.get("properties") or {}).get("role", "otros")] += 1
            # Solo el reanálisis horario (ERA5, ~5 días de retraso): sumar también "ahora" (cada 15 min) duplicaría
            rain = await self.ctx.store.series(loc["site_key"], "precipitation", start=start, agg="day", stat="sum",
                                               kind="reanalysis")
            return envelope({
                "location": {k: loc[k] for k in ("id", "name", "lat", "lon")}, "radius_km": LOW_FLIGHT_RADIUS_KM,
                "days": [{"date": d, "flights": dict(c), "total": sum(c.values())} for d, c in sorted(per_day.items())],
                "rain": [{"date": r["t"][:10], "mm": None if r["v"] is None else round(r["v"], 1)} for r in rain],
                "flights": sorted(rows, key=lambda r: r["started_at"], reverse=True)[:300],
                "note": "Altura sobre el terreno aproximada. La lluvia es la del reanálisis ERA5 (llega con unos "
                        "5 días de retraso). Las pasadas de fumigación solo se distinguen con posiciones cada pocos "
                        "minutos (receptor propio o airplanes.live).",
            }, sources=[SOURCE], total_count=len(rows))

        return router


def create_plugin() -> Plugin:
    return AirWatchPlugin()

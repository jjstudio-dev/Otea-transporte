"""Trenes de Renfe en vivo (GTFS-RT abierto, CC BY 4.0): posiciones, retrasos y cancelaciones.

Cercanías/Rodalies/Feve y Alta Velocidad, Larga y Media distancia tienen cada uno su feed. Los feeds se
refrescan cada ~30 s y no piden clave. Se leen sus versiones .json (mismo contenido que el .pb) para no depender
de protobuf. Los nombres de parada salen del GTFS estático, que se descarga una vez al día. Los trenes en vivo
van a la caché y al router propio del plugin (/v1/x/trenes/*); el core aún no tiene un tipo de objeto «tren».
"""

from datetime import timedelta

import httpx
from fastapi import APIRouter, Query

from dash_core.sdk import (
    Alert,
    ApiError,
    CoreContext,
    Event,
    LicenseNotice,
    Plugin,
    SeriesPoint,
    SourceUnavailable,
    envelope,
    iso,
    utcnow,
)

from .derive import NUCLEOS, SEVERITY, classify, delay_anomalies, feed_age_h, km, parse_alerts
from .gtfs import parse_static
from .normalize import PRODUCTS, build_trains, in_box, parse_positions, parse_trip_updates, percentile
from .pb import ProtobufError, decode_feed
from .visor import add_route_hints, enrich, parse_flota_cercanias, parse_flota_ld

SOURCE = "renfe"
DERIVED = "renfe-derivado"       # avisos y eventos calculados por Otea, no publicados por Renfe
RT_URL = "https://gtfsrt.renfe.com/{kind}{suffix}.json"
# FGC (datos abiertos, CC BY 4.0): el catálogo da la URL actual del fichero .pb de cada feed
FGC_RECORDS = "https://dadesobertes.fgc.cat/api/explore/v2.1/catalog/datasets/{dataset}/records?limit=1"
FGC_DATASETS = {"vehicle_positions": "vehicle-positions-gtfs_realtime", "trip_updates": "trip-updates-gtfs_realtime"}
# Visores web de Renfe (no son datos abiertos con licencia: opt-in en Ajustes)
VISOR_URLS = {
    "cercanias": "https://tiempo-real.renfe.com/renfe-visor/flota.json",
    "larga_distancia": "https://tiempo-real.largorecorrido.renfe.com/renfe-visor/flotaLD.json",
}
STATIC_URLS = {
    "cercanias": "https://ssl.renfe.com/ftransit/Fichero_CER_FOMENTO/fomento_transit.zip",
    "larga_distancia": "https://ssl.renfe.com/gtransit/Fichero_AV_LD/google_transit.zip",
}
STATIC_KV = "trenes:static"
CACHE_KEY = "trenes:trains"
AVISOS_KEY = "trenes:avisos"
ALERT_TTL = timedelta(hours=3)   # un aviso vive mientras siga en el feed; se renueva en cada lectura
WEB = "https://data.renfe.com/dataset/incidencias-avisos"
SENDER = "Renfe Operadora (CC BY 4.0); clasificación de Otea por palabras clave"
DELAYED_S = 300           # «con retraso»: 5 min o más
# Regiones de las métricas (oeste, sur, este, norte): el total de cada producto y los núcleos de Cercanías
REGIONS = {
    "es-cercanias": ("cercanias", None),
    "es-larga-distancia": ("larga_distancia", None),
    "es-fgc": ("fgc", None),
    "nucleo-madrid": ("cercanias", (-4.6, 40.0, -3.1, 41.0)),
    "nucleo-barcelona": ("cercanias", (1.4, 41.2, 2.9, 42.2)),
    "nucleo-valencia": ("cercanias", (-1.0, 38.8, 0.0, 39.9)),
    "nucleo-sevilla": ("cercanias", (-6.3, 37.0, -5.6, 37.7)),
    "nucleo-malaga": ("cercanias", (-4.9, 36.5, -4.2, 36.8)),
    "nucleo-bilbao": ("cercanias", (-3.2, 43.1, -2.5, 43.4)),
    "nucleo-asturias": ("cercanias", (-6.3, 43.2, -5.3, 43.6)),
    "nucleo-zaragoza": ("cercanias", (-1.2, 41.4, -0.6, 41.8)),
}
NOTICE = LicenseNotice(source=SOURCE, license="CC BY 4.0", text="Train data: Renfe Operadora (CC BY 4.0)",
                       url="https://data.renfe.com/")
FGC_NOTICE = LicenseNotice(source="fgc", license="CC BY 4.0", url="https://dadesobertes.fgc.cat/",
                           text="Train data: Ferrocarrils de la Generalitat de Catalunya (CC BY 4.0)")


class TrenesPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        self._static: dict | None = None
        self._status: dict[str, dict] = {}
        ctx.add_task("poll", self.poll, "* * * * *", run_on_start=True)
        ctx.add_task("static", self.refresh_static, "30 3 * * *", run_on_start=True)
        ctx.add_task("alerts", self.refresh_alerts, "*/3 * * * *", run_on_start=True)
        ctx.add_router(self._router())

    # ------------------------------------------------------------------ GTFS estático
    async def _static_data(self) -> dict:
        if self._static is None:
            self._static = await self.ctx.store.kv_get(STATIC_KV) or {}
        return self._static

    async def refresh_static(self) -> None:
        today = utcnow().date()
        merged: dict = {"updated_at": iso(utcnow()), "stops": {}, "trips": {}, "shapes": {}}
        async with self.ctx.ingest(SOURCE, "static") as run:
            for product, url in STATIC_URLS.items():
                resp = await self.ctx.http.get(url)
                run.calls += 1
                resp.raise_for_status()
                parsed = parse_static(resp.content, with_trips=product == "larga_distancia", today=today,
                                      with_shapes=product == "cercanias")
                merged["stops"].update(parsed["stops"])
                merged["trips"].update(parsed["trips"])
                merged["shapes"].update(parsed["shapes"])
            run.result.read = len(merged["stops"]) + len(merged["trips"])
            await self.ctx.store.kv_set(STATIC_KV, merged)
            self._static = merged

    async def options(self) -> dict:
        return await self.ctx.plugin_settings()

    # ------------------------------------------------------------------ avisos oficiales de Renfe
    async def refresh_alerts(self) -> None:
        opts = await self.options()
        now = utcnow()
        async with self.ctx.ingest(SOURCE, "alerts") as run:
            resp = await self.ctx.http.get(RT_URL.format(kind="alerts", suffix=""))
            run.calls += 1
            resp.raise_for_status()
            doc = resp.json()
            items = parse_alerts(doc)
            age = feed_age_h(doc, now.timestamp())
            stale = age is not None and age > opts["stale_feed_h"]
            for a in items:
                a["class"] = classify(a["text"], a["id"])
            self.ctx.cache.set(AVISOS_KEY, {"updated_at": iso(now), "feed_age_h": age, "stale": stale,
                                            "items": items}, 3600)
            run.result.read = len(items)
            await self.update_alerts(items, stale, now, opts)

    async def update_alerts(self, items: list[dict], stale: bool, now, opts: dict) -> None:
        """Un aviso por aviso de Renfe y ubicación afectada (parada cercana o núcleo que la contiene)."""
        stops = (await self._static_data()).get("stops") or {}
        locs = await self.ctx.store.list_locations()
        at, expires = iso(now), iso(now + ALERT_TTL)
        alerts, events, keep = [], [], []
        for a in items:
            cls = a["class"]
            if cls is None:
                continue
            level = "yellow" if stale and cls["level"] in ("orange", "red") else cls["level"]
            points = [(stops[s][1], stops[s][2], stops[s][0]) for s in a["stops"] if s in stops]
            names = [NUCLEOS[n][0] for n in a["nucleos"]]
            where = names[0] if names else (points[0][2] if points else "Renfe")
            headline_base = f"{where}: {a['text'][:160]}"
            if level in ("orange", "red") and not stale:
                lat, lon = points[0][:2] if points else NUCLEOS[a["nucleos"][0]][1:3] if a["nucleos"] else (None, None)
                events.append(Event(SOURCE, a["id"], "rail_incident", a["start"] or at, lat=lat, lon=lon,
                                    title=headline_base, updated_at=at, url=WEB, origin="official", properties={
                                        "level": level, "hazard": cls["hazard"], "text": a["text"],
                                        "routes": a["routes"], "stops": a["stops"], "nucleos": names}))
            for loc in locs:
                near_stop = min(((km(loc["lat"], loc["lon"], lat, lon), name) for lat, lon, name in points),
                                default=None)
                if near_stop and near_stop[0] <= opts["radius_km"]:
                    why = f"a {near_stop[0]:.0f} km de {loc['name']} ({near_stop[1]})"
                elif any(km(loc["lat"], loc["lon"], *NUCLEOS[n][1:3]) <= NUCLEOS[n][3] for n in a["nucleos"]):
                    why = f"en el núcleo de {loc['name']}"
                else:
                    continue
                ext = f"{a['id']}:{loc['id']}"
                keep.append(ext)
                late_note = " El feed de Renfe lleva tiempo sin actualizarse: puede estar desfasado." if stale else ""
                alerts.append(Alert(
                    SOURCE, ext, "Aviso de Renfe", SEVERITY[level], at, expires, onset=a["start"], certainty="observed",
                    urgency="expected" if cls["hazard"] == "rail-works" else "immediate", level=level,
                    hazard=cls["hazard"], headline=f"{headline_base} · {why}"[:300],
                    description=a["text"] + late_note, language="es", sender=SENDER, web=WEB,
                    areas=[{"name": loc["name"], "geocodes": {"location_id": loc["id"]}}],
                    geometry={"type": "Point", "coordinates": [points[0][1], points[0][0]]} if points else None,
                    properties={"id": a["id"], "routes": a["routes"], "stops": a["stops"], "stale_feed": stale}))
        if events:
            await self.ctx.store.upsert_events(events)
        if alerts:
            await self.ctx.store.upsert_alerts(alerts)
        await self.ctx.store.supersede_alerts(SOURCE, keep=keep)

    # ------------------------------------------------------------------ incidencias derivadas de los retrasos
    async def analyze(self, trains: list[dict], cancelled: dict[str, int], now, opts: dict) -> None:
        at = iso(now)
        events, alerts, keep = [], [], []
        locs = await self.ctx.store.list_locations()
        found = delay_anomalies(trains, min_trains=opts["min_trains"], delay_min=opts["delay_alert_min"])
        for d in found:
            events.append(Event(DERIVED, f"delays:{d['nucleo']}:{at[:13]}", "rail_delays", at, lat=d["lat"],
                                lon=d["lon"], magnitude=d["p90_min"], magnitude_unit="min", origin="derived",
                                updated_at=at,
                                title=f"{d['name']}: retrasos generalizados en Cercanías (p90 {d['p90_min']:g} min)",
                                properties={k: d[k] for k in ("nucleo", "trains", "late", "p90_min")}))
            level = "orange" if d["p90_min"] >= 2 * opts["delay_alert_min"] else "yellow"
            for loc in locs:
                if km(loc["lat"], loc["lon"], d["lat"], d["lon"]) > NUCLEOS[d["nucleo"]][3]:
                    continue
                ext = f"delays:{d['nucleo']}:{loc['id']}"
                keep.append(ext)
                alerts.append(Alert(
                    DERIVED, ext, "Retrasos generalizados en Cercanías", SEVERITY[level], at,
                    iso(now + timedelta(minutes=20)), certainty="possible", urgency="immediate", level=level,
                    hazard="rail-delays",
                    headline=f"{d['name']}: {d['late']} de {d['trains']} trenes con retraso (p90 {d['p90_min']:g} min)",
                    language="es", sender="Otea (cálculo con datos GTFS-RT de Renfe; no es un aviso oficial)",
                    areas=[{"name": loc["name"], "geocodes": {"location_id": loc["id"]}}],
                    geometry={"type": "Point", "coordinates": [d["lon"], d["lat"]]},
                    properties={"derived": True, **d}))
        for product, count in cancelled.items():
            if count >= opts["cancelled_trips"]:
                events.append(Event(DERIVED, f"cancelled:{product}:{at[:13]}", "rail_cancellations", at,
                                    origin="derived", magnitude=float(count), magnitude_unit="trenes", updated_at=at,
                                    title=f"{count} trenes cancelados a la vez ({PRODUCTS[product]['label']})",
                                    properties={"product": product}))
        if events:
            await self.ctx.store.upsert_events(events)
        if alerts:
            await self.ctx.store.upsert_alerts(alerts)
        await self.ctx.store.supersede_alerts(DERIVED, keep=keep)

    # ------------------------------------------------------------------ feeds en tiempo real
    async def _get_fgc(self, kind: str, run) -> dict:
        """El catálogo de FGC devuelve la URL vigente del .pb; se decodifica a la forma del JSON de Renfe."""
        meta = await self.ctx.http.get(FGC_RECORDS.format(dataset=FGC_DATASETS[kind]))
        run.calls += 1
        meta.raise_for_status()
        try:
            url = meta.json()["results"][0]["file"]["url"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"FGC: el catálogo no trae el fichero de {kind}") from exc
        resp = await self.ctx.http.get(url)
        run.calls += 1
        resp.raise_for_status()
        return decode_feed(resp.content)

    async def _get_json(self, kind: str, product: str, run) -> dict:
        if product == "fgc":
            return await self._get_fgc(kind, run)
        resp = await self.ctx.http.get(RT_URL.format(kind=kind, suffix=PRODUCTS[product]["suffix"]))
        run.calls += 1
        resp.raise_for_status()
        return resp.json()

    async def _add_visor(self, trains: list[dict], static: dict, run) -> str | None:
        """Enriquece los trenes con los visores web de Renfe. Si fallan, el mapa sigue con el GTFS-RT."""
        try:
            cer = await self.ctx.http.get(VISOR_URLS["cercanias"])
            ld = await self.ctx.http.get(VISOR_URLS["larga_distancia"])
            run.calls += 2
            cer.raise_for_status()
            ld.raise_for_status()
            enrich(trains, parse_flota_cercanias(cer.json()), parse_flota_ld(ld.json()), static.get("stops") or {})
        except (httpx.HTTPError, ValueError) as exc:
            return f"{type(exc).__name__}: {exc}"
        return None

    async def poll(self) -> None:
        now = iso(utcnow())
        static = await self._static_data()
        trains: list[dict] = []
        cancelled: dict[str, int] = {}
        errors: dict[str, str] = {}
        async with self.ctx.ingest(SOURCE, "positions") as run:
            for product in PRODUCTS:
                try:
                    vehicles = await self._get_json("vehicle_positions", product, run)
                    updates = await self._get_json("trip_updates", product, run)
                except (httpx.HTTPError, ValueError, ProtobufError) as exc:
                    errors[product] = f"{type(exc).__name__}: {exc}"
                    continue
                delays = parse_trip_updates(updates)
                trains += build_trains(parse_positions(vehicles, product), delays, static)
                cancelled[product] = sum(1 for d in delays.values() if d["cancelled"])
                self._status[product] = {"at": now, "trains": sum(1 for t in trains if t["product"] == product),
                                         "feed_at": (vehicles.get("header") or {}).get("timestamp")}
            if len(errors) == len(PRODUCTS):
                detail = "; ".join(f"{p}: {e}" for p, e in errors.items())
                raise RuntimeError("GTFS-RT (Renfe y FGC) no responde: " + detail)
            # Si un producto falla se conservan sus trenes anteriores: el mapa no pierde medio país por un 5xx
            previous = (self.ctx.cache.get(CACHE_KEY) or {}).get("items", [])
            trains += [t for t in previous if t["product"] in errors]
            run.result.read = len(trains)
            opts = await self.options()
            visor_error = await self._add_visor(trains, static, run) if opts["use_visor"] else None
            add_route_hints(trains, static.get("stops") or {})
            await self.analyze(trains, cancelled, utcnow(), opts)
            self.ctx.cache.set(CACHE_KEY, {"updated_at": now, "items": trains, "sources": [SOURCE],
                                           "errors": errors, "visor": opts["use_visor"],
                                           "visor_error": visor_error}, 600)
            run.add(await self.ctx.store.upsert_series(self._metrics(trains, cancelled, errors, now)))

    @staticmethod
    def _metrics(trains: list[dict], cancelled: dict[str, int], failed: dict[str, str], at: str) -> list[SeriesPoint]:
        """Actividad y puntualidad por producto y núcleo (b). Un producto caído no escribe ceros falsos."""
        points = []
        for region, (product, box) in REGIONS.items():
            if product in failed:
                continue
            inside = [t for t in trains if t["product"] == product and (box is None or in_box(t, box))]
            known = [max(0, t["delay_s"]) for t in inside if t["delay_s"] is not None and not t["cancelled"]]
            values = [("trains.count", float(len(inside))),
                      ("trains.delayed", float(sum(1 for d in known if d >= DELAYED_S)))]
            if box is None:
                values.append(("trains.cancelled", float(cancelled.get(product, 0))))
            p90 = percentile(known, 0.9)
            if p90 is not None:
                values.append(("trains.delay_p90_s", p90))
            for key, value in values:
                unit = "s" if key.endswith("_s") else "count"
                points.append(SeriesPoint(SOURCE, key, at, value, region=region, unit=unit, kind="derived"))
        return points

    @staticmethod
    def _located(alert: dict, stops: dict) -> dict:
        """El aviso con un punto para centrar el mapa: su primera parada conocida o, si no, el núcleo afectado."""
        found = next((stops[s] for s in alert["stops"] if s in stops), None)
        if found:
            return {**alert, "lat": found[1], "lon": found[2], "where": found[0]}
        if alert["nucleos"]:
            name, lat, lon, _ = NUCLEOS[alert["nucleos"][0]]
            return {**alert, "lat": lat, "lon": lon, "where": name}
        return {**alert, "lat": None, "lon": None, "where": None}

    # ------------------------------------------------------------------ API
    def _router(self) -> APIRouter:
        router = APIRouter()

        def live() -> dict:
            data = self.ctx.cache.get(CACHE_KEY)
            if not data:
                raise SourceUnavailable(SOURCE, "aún no hay lectura de trenes")
            return data

        @router.get("/trains", summary="Trenes en vivo: Renfe (Cercanías y AV/LD/MD) y FGC")
        async def trains(product: str | None = Query(None, pattern="^(cercanias|larga_distancia|fgc)$"),
                         line: str | None = Query(None, max_length=12),
                         min_delay_s: int | None = Query(None, ge=0, le=86400)):
            data = live()
            items = [t for t in data["items"]
                     if (product is None or t["product"] == product) and (line is None or t["line"] == line)
                     and (min_delay_s is None or (t["delay_s"] or 0) >= min_delay_s)]
            return envelope({"updated_at": data["updated_at"], "items": items, "errors": data.get("errors") or {},
                             "visor": data.get("visor", False), "visor_error": data.get("visor_error")},
                            sources=[SOURCE, "fgc"], license_notices=[NOTICE, FGC_NOTICE])

        @router.get("/routes", summary="Trazado de las líneas de Cercanías (GeoJSON); larga distancia no lo publica")
        async def routes(line: str | None = Query(None, max_length=12),
                         nucleus: str | None = Query(None, max_length=3)):
            shapes = (await self._static_data()).get("shapes") or {}
            features = [{"type": "Feature", "id": sid,
                         "properties": {"id": sid, "line": sh["line"], "nucleus": sh["nucleus"], "color": sh["color"],
                                        "product": "cercanias"},
                         "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in sh["pts"]]}}
                        for sid, sh in sorted(shapes.items())
                        if (line is None or sh["line"] == line) and (nucleus is None or sh["nucleus"] == nucleus)]
            return envelope({"type": "FeatureCollection", "features": features,
                             "status": "ok" if shapes else "pending"},
                            total_count=len(features), sources=[SOURCE], license_notices=[NOTICE])

        @router.get("/trains/{train_id}", summary="Ficha de un tren: posición, línea, retraso y próxima parada")
        async def train(train_id: str):
            data = live()
            found = next((t for t in data["items"] if t["id"] == train_id), None)
            if found is None:
                raise ApiError(404, "NOT_FOUND", f"Tren {train_id} no está en circulación en el último feed")
            return envelope(found, sources=[SOURCE, "fgc"], license_notices=[NOTICE, FGC_NOTICE])

        @router.get("/alerts", summary="Avisos oficiales de Renfe, con su clasificación por palabras clave")
        async def alerts(min_level: str = Query("green", pattern="^(green|yellow|orange|red)$")):
            data = self.ctx.cache.get(AVISOS_KEY)
            if not data:
                raise SourceUnavailable(SOURCE, "aún no hay lectura de avisos")
            rank = {"green": 0, "yellow": 1, "orange": 2, "red": 3}
            stops = (await self._static_data()).get("stops") or {}
            items = [self._located(a, stops) for a in data["items"]
                     if a["class"] and rank[a["class"]["level"]] >= rank[min_level]]
            return envelope({**data, "items": items}, sources=[SOURCE, "fgc"], license_notices=[NOTICE, FGC_NOTICE])

        @router.get("/status", summary="Estado de los feeds de Renfe y del GTFS estático")
        async def status():
            static = await self._static_data()
            return envelope({"products": self._status, "delayed_threshold_s": DELAYED_S,
                             "static": {"updated_at": static.get("updated_at"), "stops": len(static.get("stops") or {}),
                                        "trips": len(static.get("trips") or {})}},
                            sources=[SOURCE, "fgc"], license_notices=[NOTICE, FGC_NOTICE])

        return router


def create_plugin() -> Plugin:
    return TrenesPlugin()

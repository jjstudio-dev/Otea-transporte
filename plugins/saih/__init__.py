"""SAIH: caudales de ríos y ramblas, lluvia y embalses en tiempo real, con avisos de crecida para tus ubicaciones.

Fase 1: SAIH Júcar (saih.chj.es, Confederación Hidrográfica del Júcar; verificado el 21-10-2026). Sus páginas
públicas de mapa llevan los datos como JSON (80 aforos con umbrales oficiales, 183 pluviómetros y 25 embalses,
cada 5 minutos). Se leen las tres páginas cada 5 minutos, una carga mínima. Los datos son provisionales.

Lo que está a menos de `radius_km` (ajuste, 50 km por defecto) de alguna ubicación se guarda como historial
(`observations`) y genera avisos derivados en /v1/alerts, marcados como cálculo de Otea: no sustituyen a
AEMET, a la CHJ, al 112 ni a ES-Alert. Avisos:
- caudal por encima del umbral oficial amarillo, naranja o rojo de la estación;
- subida rápida (el caudal se duplica en 20 minutos) aunque aún no llegue al umbral;
- estación sin datos o en error cuando su último caudal estaba en umbral (el sensor puede haberse dañado);
- lluvia intensa en 1 h o en 12 h (umbrales orientativos);
- embalse a menos de 2 m (amarillo) o de 0,5 m (naranja) de la cota de vertido.

Otras cuencas (Ebro, Segura, Guadalquivir…) entrarán como adaptadores nuevos en BASINS.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query

from dash_core.sdk import (
    Alert,
    ApiError,
    CoreContext,
    LicenseNotice,
    Observation,
    Plugin,
    SourceUnavailable,
    envelope,
    iso,
    station_key,
    utcnow,
)

from .normalize import (
    RAIN_THRESHOLDS,
    RISE_WINDOW_MIN,
    extract_array,
    gauges,
    level_for,
    near,
    rain_gauges,
    rapid_rise,
    reservoirs,
)

SOURCE = "saih"
PRODUCT = "realtime"
SNAPSHOT_TTL_S = 3600
ALERT_TTL = timedelta(minutes=30)       # se renueva cada 5 min mientras dure la situación
# Cuenca -> páginas y nombre del array de cada una
BASINS = {
    "jucar": {
        "name": "SAIH Júcar (CHJ)",
        "base": "https://saih.chj.es",
        "pages": {"gauges": ("/mapa-aforos", "aforos"), "rain": ("/mapa-lluvias", "estaciones"),
                  "reservoirs": ("/mapa-embalses", "embalses")},
    },
}
NOTICE = LicenseNotice(source=SOURCE, license="Reutilización de información del sector público (Ley 37/2007)",
                       text="SAIH Júcar · Confederación Hidrográfica del Júcar (datos provisionales en tiempo real)",
                       url="https://saih.chj.es/disclaimer")
SEVERITY = {"yellow": "moderate", "orange": "severe", "red": "extreme"}
_LEVEL_ES = {"yellow": "amarillo", "orange": "naranja", "red": "rojo"}
SENDER = "Otea (cálculo con datos del SAIH; no es un aviso oficial)"
INSTRUCTION = ("Sigue los avisos oficiales (AEMET, Confederación Hidrográfica, Protección Civil y 112). No cruces "
               "cauces, ramblas ni pasos inundados y aléjate de las zonas bajas.")


class SaihPlugin(Plugin):
    def register(self, ctx: CoreContext) -> None:
        self.ctx = ctx
        ctx.add_task("realtime", self.poll, "*/5 * * * *", run_on_start=True)
        router = APIRouter()

        @router.get("/estaciones", summary="Estado actual de todas las estaciones (aforos, lluvia y embalses)")
        async def stations():
            return envelope(await self._state(), sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        @router.get("/cercanas", summary="Estaciones cerca de una ubicación, de la más cercana a la más lejana")
        async def nearby(location_id: str, radius_km: Annotated[float | None, Query(gt=0, le=500)] = None):
            loc = await ctx.store.get_location(location_id)
            if loc is None:
                raise ApiError(404, "NOT_FOUND", f"Ubicación desconocida: {location_id}")
            radius_km = radius_km or (await self.options())["radius_km"]
            state = await self._state()
            data = {k: near(state.get(k, []), [loc], radius_km) for k in ("gauges", "rain", "reservoirs")}
            return envelope({"radius_km": radius_km, "fetched_at": state.get("fetched_at"), **data},
                            sources=[SOURCE], license_notices=[NOTICE],
                            freshness=await ctx.freshness([SOURCE], PRODUCT))

        @router.get("/serie/{item_id}", summary="Historial de una estación cercana (caudal, lluvia o volumen)")
        async def series(item_id: str, hours: Annotated[int, Query(ge=1, le=24 * 30)] = 24):
            variable = {"gauge": "river_discharge", "rain": "precipitation_1h",
                        "reservoir": "reservoir_volume"}[self._kind(item_id)]
            rows = await ctx.store.series(station_key(SOURCE, item_id), variable,
                                          start=iso(utcnow() - timedelta(hours=hours)))
            return envelope({"id": item_id, "variable": variable, "points": [[r["t"], r["v"]] for r in rows]},
                            sources=[SOURCE], license_notices=[NOTICE])

        ctx.add_router(router)

    @staticmethod
    def _kind(item_id: str) -> str:
        local = item_id.split(":", 1)[-1]
        return "rain" if local.startswith("p") else "reservoir" if local.startswith("e") else "gauge"

    async def options(self) -> dict:
        """Ajustes ya en la forma que usa el código."""
        o = await self.ctx.plugin_settings()
        return {**o, "rain": {"lluvia_1h": tuple(o["rain_1h_mm"]), "lluvia_12h": tuple(o["rain_12h_mm"])},
                "spill": (o["spill_yellow_m"], o["spill_orange_m"])}

    async def _state(self) -> dict:
        snap = await self.ctx.store.get_snapshot(SOURCE, "state", allow_expired=True)
        return snap["data"] if snap else {"fetched_at": None, "gauges": [], "rain": [], "reservoirs": []}

    # ------------------------------------------------------------------ ingesta
    async def fetch(self, run, now: datetime, opts: dict) -> dict:
        state: dict = {"fetched_at": iso(now), "gauges": [], "rain": [], "reservoirs": []}
        parse = {"gauges": gauges,
                 "rain": lambda items, t, b: rain_gauges(items, t, b, opts["rain"]),
                 "reservoirs": lambda items, t, b: reservoirs(items, t, b, opts["spill"])}
        failed = []
        for basin, spec in BASINS.items():
            for kind, (path, var) in spec["pages"].items():
                try:
                    resp = await self.ctx.http.get(spec["base"] + path)
                    run.calls += 1
                    resp.raise_for_status()
                    state[kind] += parse[kind](extract_array(resp.text, var), now, basin)
                except Exception as exc:  # una página caída no impide leer las demás
                    failed.append(f"{basin}{path}: {exc}")
        if failed and not any(state[k] for k in ("gauges", "rain", "reservoirs")):
            raise SourceUnavailable(SOURCE, "; ".join(failed))
        for msg in failed:
            self.ctx.log.warning("saih: %s", msg)
        return state

    async def poll(self, now: datetime | None = None) -> None:
        now = now or utcnow()
        opts = await self.options()
        radius = opts["radius_km"]
        async with self.ctx.ingest(SOURCE, PRODUCT) as run:
            state = await self.fetch(run, now, opts)
            await self.ctx.store.put_snapshot(SOURCE, "state", state, SNAPSHOT_TTL_S)
            locs = await self.ctx.store.list_locations()
            rows = []
            for g in near(state["gauges"], locs, radius):
                if g["state"] == "ok" and g["flow_m3s"] is not None:
                    rows.append(Observation(SOURCE, "measured", station_key(SOURCE, g["id"]), "river_discharge",
                                            g["observed_at"], g["flow_m3s"]))
            for p in near(state["rain"], locs, radius):
                if p["state"] == "ok" and p["lluvia_1h"] is not None:
                    rows.append(Observation(SOURCE, "measured", station_key(SOURCE, p["id"]), "precipitation_1h",
                                            p["observed_at"], p["lluvia_1h"]))
            for e in near(state["reservoirs"], locs, radius):
                if e["state"] == "ok" and e["volume_hm3"] is not None:
                    rows.append(Observation(SOURCE, "measured", station_key(SOURCE, e["id"]), "reservoir_volume",
                                            e["observed_at"], e["volume_hm3"]))
            if rows:
                run.add(await self.ctx.store.upsert_observations(rows))
        await self.update_alerts(state, locs, now, opts)

    # ------------------------------------------------------------------ avisos
    async def _recent_flows(self, item_id: str, now: datetime, minutes: int) -> list[dict]:
        return await self.ctx.store.series(station_key(SOURCE, item_id), "river_discharge",
                                           start=iso(now - timedelta(minutes=minutes)), end=iso(now))

    async def gauge_alert(self, g: dict, now: datetime) -> tuple[str, str, str] | None:
        """(nivel, título, detalle) del aviso de un aforo, o None."""
        th = g["thresholds_m3s"]
        if g["state"] != "ok":
            # Sin datos o en error: avisa si lo último que se midió (2 h) estaba en umbral
            last = [r for r in await self._recent_flows(g["id"], now, 120) if r["v"] is not None]
            lv = level_for(last[-1]["v"], th) if last and th else None
            if lv and lv != "green":
                return ("orange", "Estación de aforo sin datos con caudal alto",
                        f"{g['name']} dejó de transmitir (último dato {last[-1]['v']:.1f} m³/s a las "
                        f"{last[-1]['t']}). El sensor puede estar dañado por la crecida.")
            return None
        level = g["level"]
        if level and level != "green":
            return (level, f"Caudal en umbral {_LEVEL_ES[level]}",
                    f"{g['name']}: {g['flow_m3s']:.1f} m³/s (umbrales {th[0]:g} / {th[1]:g} / {th[2]:g} m³/s).")
        before = await self._recent_flows(g["id"], now - timedelta(minutes=RISE_WINDOW_MIN - 5), 15)
        if before and rapid_rise(g["flow_m3s"], before[0]["v"], th):
            return ("yellow", "Subida rápida de caudal",
                    f"{g['name']}: de {before[0]['v']:.1f} a {g['flow_m3s']:.1f} m³/s en unos {RISE_WINDOW_MIN} min.")
        return None

    @staticmethod
    def rain_alert(p: dict, thresholds: dict = RAIN_THRESHOLDS) -> tuple[str, str, str] | None:
        if not p["level"] or p["level"] == "green":
            return None
        t1, t12 = thresholds["lluvia_1h"], thresholds["lluvia_12h"]
        return (p["level"], "Lluvia intensa en un pluviómetro cercano",
                f"{p['name']}: {p['lluvia_1h'] or 0:.1f} mm en 1 h y {p['lluvia_12h'] or 0:.1f} mm en 12 h "
                f"(umbrales orientativos 1 h: {t1[0]}/{t1[1]}/{t1[2]} mm; 12 h: {t12[0]}/{t12[1]}/{t12[2]} mm).")

    @staticmethod
    def reservoir_alert(e: dict) -> tuple[str, str, str] | None:
        if e["level"] == "orange":
            return ("orange", "Embalse a punto de verter",
                    f"{e['name']}: a {e['margin_m']:.2f} m de la cota de vertido ({e['percent']} % lleno, salida "
                    f"{e['outflow_m3s'] or 0:.1f} m³/s).")
        if e["level"] == "yellow":
            return ("yellow", "Embalse cerca de la cota de vertido",
                    f"{e['name']}: a {e['margin_m']:.2f} m de la cota de vertido ({e['percent']} % lleno).")
        return None

    async def update_alerts(self, state: dict, locs: list[dict], now: datetime, opts: dict) -> None:
        alerts, keep = [], []
        by_id = {loc["id"]: loc for loc in locs}
        radius = opts["radius_km"]
        checks = [(g, await self.gauge_alert(g, now)) for g in near(state["gauges"], locs, radius)]
        checks += [(p, self.rain_alert(p, opts["rain"])) for p in near(state["rain"], locs, radius)]
        checks += [(e, self.reservoir_alert(e)) for e in near(state["reservoirs"], locs, radius)]
        for item, found in checks:
            if not found:
                continue
            level, title, detail = found
            loc = by_id[item["near_location"]]
            ext = f"{item['id']}:{level}"
            keep.append(ext)
            hazard = "rain" if item["kind"] == "rain" else "flood"
            alerts.append(Alert(
                SOURCE, ext, title, SEVERITY[level], iso(now), iso(now + ALERT_TTL), onset=item.get("observed_at"),
                certainty="observed", urgency="immediate", level=level, hazard=hazard,
                headline=f"{title} a {item['distance_km']:.0f} km de {loc['name']}",
                description=detail + " Datos provisionales del SAIH, sin depurar.", instruction=INSTRUCTION,
                language="es", sender=SENDER, web=item.get("url") or BASINS[item["basin"]]["base"],
                areas=[{"name": loc["name"], "geocodes": {"location_id": loc["id"]}}],
                geometry={"type": "Point", "coordinates": [item["lon"], item["lat"]]},
                properties={"derived": True, "station": item["id"], "kind": item["kind"],
                            "distance_km": item["distance_km"]}))
        if alerts:
            await self.ctx.store.upsert_alerts(alerts)
        await self.ctx.store.supersede_alerts(SOURCE, keep=keep)


def create_plugin() -> Plugin:
    return SaihPlugin()

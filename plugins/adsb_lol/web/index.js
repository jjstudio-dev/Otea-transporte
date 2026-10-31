// Parte web de adsb-lol (webApi 1): capa de aviones en el mapa y widget de actividad en el Panel.
import { definePlugin } from "/js/plugins.js";

function planeIcon(color) {
  return () => {
    const c = document.createElement("canvas"); c.width = c.height = 32;
    const g = c.getContext("2d"); g.translate(16, 16); g.fillStyle = color; g.strokeStyle = "#000"; g.lineWidth = 1.5;
    g.beginPath(); g.moveTo(0, -14); g.lineTo(4, -2); g.lineTo(13, 4); g.lineTo(13, 7); g.lineTo(3, 4); g.lineTo(2, 11);
    g.lineTo(6, 14); g.lineTo(-6, 14); g.lineTo(-2, 11); g.lineTo(-3, 4); g.lineTo(-13, 7); g.lineTo(-13, 4); g.lineTo(-4, -2);
    g.closePath(); g.fill(); g.stroke(); return c;
  };
}

/** «hace 12 s», «hace 3 min» a partir de segundos. */
function ageText(s) {
  if (s == null) return "–";
  return s < 90 ? `hace ${Math.round(s)} s` : `hace ${Math.round(s / 60)} min`;
}

async function showAircraft(a, { api, esc, compass, ui }) {
  ui.show(`<b>${esc(a.label)}</b> <small>${esc(a.type || "")} ${esc(a.registration || "")}</small>
    ${a.military ? ` <span class="pill">militar</span>` : ""}${a.emergency ? ` <span class="pill">EMERGENCIA ${esc(a.emergency)}</span>` : ""}
    <dl class="kv"><dt>Altitud</dt><dd>${a.alt_m != null ? Math.round(a.alt_m).toLocaleString("es-ES") + " m" : "–"}</dd>
    <dt>Velocidad</dt><dd>${a.speed_ms != null ? Math.round(a.speed_ms * 3.6) + " km/h" : "–"}</dd>
    <dt>Rumbo</dt><dd>${a.heading_deg != null ? Math.round(a.heading_deg) + "° " + compass(a.heading_deg) : "–"}</dd>
    <dt>Squawk</dt><dd>${esc(a.squawk || "–")}</dd><dt>GNSS</dt><dd>${a.gnss_degraded ? "degradado (NACp " + a.nac_p + ")" : "ok"}</dd>
    <dt>ICAO</dt><dd>${esc(a.id)}</dd>
    <dt>Posición medida</dt><dd>${ageText(a.seen_pos_s)} · en el mapa se extrapola por el rumbo</dd>
    <dt>Lectura de Otea</dt><dd>${a.updated_at ? ageText((Date.now() - Date.parse(a.updated_at)) / 1000) : "–"}</dd></dl><div id="route" class="muted">Buscando ruta…</div>`);
  const [detail, trail] = await Promise.allSettled([api(`/x/adsb-lol/aircraft/${a.id}`), api(`/tracks/aircraft/${a.id}?hours=3`)]);
  const r = detail.status === "fulfilled" ? detail.value.data.route : null;
  ui.set("route", r ? `<b>${esc(r.origin?.iata_code || r.origin?.icao_code || "?")}</b> ${esc(r.origin?.municipality || "")} →
    <b>${esc(r.destination?.iata_code || r.destination?.icao_code || "?")}</b> ${esc(r.destination?.municipality || "")}
    <br><small>${esc(r.airline?.name || "")} · ruta: adsbdb.com (no se almacena)</small>` : "Ruta desconocida");
  if (trail.status === "fulfilled") ui.drawTrail(trail.value.data.trail);
}

export default definePlugin({
  id: "adsb-lol",
  webApi: 1,
  icons: { plane: planeIcon("#ffd60a"), "plane-mil": planeIcon("#ff453a") },
  overlays: [{
    id: "aircraft",
    label: "Aviones en vivo (España)",
    defaultOn: false,       // mueve marcas a 30 fps: se activa a mano
    refreshMs: 30000,
    attribution: "adsb.lol (ODbL)",
    load: async ({ api }) => {
      const d = (await api("/tracks?type=aircraft")).data;
      return d.items.map((a) => ({ ...a, updated_at: d.updated_at }));
    },
    // id y speed_ms: el mapa mueve el avión por su rumbo entre lecturas, sin saltos
    mark: (a) => ({ id: a.id, lon: a.lon, lat: a.lat, alt_m: a.alt_m || 0, icon: a.military ? "plane-mil" : "plane",
                    rotation: a.heading_deg || 0, speed_ms: a.speed_ms, label: a.label }),
    pick: showAircraft,
    status: (items) => `${items.length} aviones`,
  }],
  widgets: [{
    id: "activity",
    title: "Aviones sobre la Península (48 h)",
    category: "trafico",
    span: 6,
    order: 20,
    async render(el, { api, qs, chart, timeAxis, valueAxis }) {
      const since = new Date(Date.now() - 2 * 86400e3).toISOString();
      const [ac, mil] = await Promise.all([
        api(`/series/aircraft.count${qs({ region: "es-peninsula", from: since })}`),
        api(`/series/aircraft.military${qs({ region: "es-peninsula", from: since })}`),
      ]);
      if (!ac.data.length) { el.innerHTML = `<div class="empty">Sin datos de aviones todavía.</div>`; return; }
      el.innerHTML = `<div class="chart"></div>`;
      chart(el.firstElementChild, {
        xAxis: timeAxis(), yAxis: valueAxis("aviones", { scale: false, min: 0 }),
        series: [
          { name: "Aviones en vuelo", type: "line", showSymbol: false, data: ac.data.map((p) => [p.t, p.v]) },
          { name: "Militares visibles", type: "line", showSymbol: false, data: mil.data.map((p) => [p.t, p.v]) },
        ],
      });
    },
  }],
});

// Parte web de trenes (webApi 1): capa de trenes de Renfe en el mapa y widget de puntualidad en el Panel.
import { definePlugin } from "/js/plugins.js";

const DELAYED_S = 300;

function trainIcon(color) {
  return () => {
    const c = document.createElement("canvas"); c.width = c.height = 28;
    const g = c.getContext("2d"); g.fillStyle = color; g.strokeStyle = "#000"; g.lineWidth = 1.5;
    g.beginPath(); g.roundRect(6, 3, 16, 22, 5); g.fill(); g.stroke();
    g.fillStyle = "#fff"; g.fillRect(9, 7, 10, 6);
    g.beginPath(); g.arc(10.5, 20, 1.6, 0, 7); g.arc(17.5, 20, 1.6, 0, 7); g.fill();
    return c;
  };
}

/** «a tiempo», «+7 min», «3 min antes» a partir de segundos (null = el feed no lo da). */
function delayText(s) {
  if (s == null) return "sin dato";
  const m = Math.round(Math.abs(s) / 60);
  if (m === 0) return "a tiempo";
  return s > 0 ? `+${m} min` : `${m} min antes`;
}

function icon(t) {
  if (t.cancelled) return "train-cancelled";
  if (t.delay_s == null) return "train-unknown";
  return t.delay_s >= DELAYED_S ? "train-late" : "train-ok";
}

function showTrain(t, { esc, ui }) {
  const prod = { cercanias: "Cercanías / Rodalies / Feve", fgc: "FGC (Ferrocarrils de la Generalitat)" }[t.product] || "Alta Velocidad / Larga / Media distancia";
  ui.show(`<b>${esc(t.line || t.label)}</b> <small>${esc(t.commercial_number ? "tren " + t.commercial_number : t.label)}</small>
    ${t.cancelled ? ` <span class="pill">CANCELADO</span>` : ""}
    <dl class="kv"><dt>Servicio</dt><dd>${esc(prod)}</dd>
    <dt>Retraso</dt><dd>${esc(delayText(t.delay_s))}</dd>
    <dt>Estado</dt><dd>${esc({ stopped: "parado en", arriving: "llegando a", moving: "en ruta hacia" }[t.status] || "cerca de")}
      ${esc(t.stop_name || t.stop_id || "–")}</dd>
    <dt>Siguiente parada</dt><dd>${esc(t.next_stop_name || t.next_stop_id || "–")}${t.next_stop_at ? " · " + esc(t.next_stop_at.slice(11, 16)) + " UTC" : ""}</dd>
    ${t.visor ? `<dt>Trayecto</dt><dd>${esc(t.origin_name || t.origin_id || "–")} → ${esc(t.destination_name || t.destination_id || "–")}</dd>
    <dt>Parada anterior</dt><dd>${esc(t.prev_stop_name || t.prev_stop_id || "–")}</dd>
    ${t.track ? `<dt>Vía</dt><dd>${esc(t.track)}${t.next_track && t.next_track !== t.track ? " → " + esc(t.next_track) : ""}</dd>` : ""}
    ${t.unit ? `<dt>Material</dt><dd>${esc(t.unit)}</dd>` : ""}
    ${t.accessible != null ? `<dt>Accesible</dt><dd>${t.accessible ? "sí" : "no"}</dd>` : ""}` : ""}
    <dt>Medido</dt><dd>${esc(t.updated_at || "–")}</dd></dl>
    <small class="muted">Datos de Renfe Operadora (CC BY 4.0). El feed no trae rumbo ni velocidad.${t.visor ? " Trayecto, vía y material: visores de tiempo real de Renfe (opcional, en Ajustes)." : ""}</small>`);
}

export default definePlugin({
  id: "trenes",
  webApi: 1,
  icons: { "train-ok": trainIcon("#30d158"), "train-late": trainIcon("#ff9f0a"),
           "train-cancelled": trainIcon("#ff453a"), "train-unknown": trainIcon("#8e8e93") },
  overlays: [{
    id: "trains",
    label: "Trenes de Renfe en vivo",
    defaultOn: false,
    refreshMs: 30000,
    attribution: "Renfe Operadora (CC BY 4.0)",
    load: async ({ api }) => (await api("/x/trenes/trains")).data.items,
    mark: (t) => ({ id: t.id, lon: t.lon, lat: t.lat, icon: icon(t), label: t.line || t.label }),
    pick: showTrain,
    status: (items) => `${items.length} trenes · ${items.filter((t) => (t.delay_s || 0) >= DELAYED_S).length} con retraso`,
  }],
  widgets: [{
    id: "punctuality",
    title: "Trenes con retraso en Cercanías (48 h)",
    category: "trafico",
    span: 6,
    order: 30,
    async render(el, { api, qs, chart, timeAxis, valueAxis }) {
      const since = new Date(Date.now() - 2 * 86400e3).toISOString();
      const [all, late] = await Promise.all([
        api(`/series/trains.count${qs({ region: "es-cercanias", from: since })}`),
        api(`/series/trains.delayed${qs({ region: "es-cercanias", from: since })}`),
      ]);
      if (!all.data.length) { el.innerHTML = `<div class="empty">Sin datos de trenes todavía.</div>`; return; }
      el.innerHTML = `<div class="chart"></div>`;
      chart(el.firstElementChild, {
        xAxis: timeAxis(), yAxis: valueAxis("trenes", { scale: false, min: 0 }),
        series: [
          { name: "Trenes en circulación", type: "line", showSymbol: false, data: all.data.map((p) => [p.t, p.v]) },
          { name: "Con ≥ 5 min de retraso", type: "line", showSymbol: false, data: late.data.map((p) => [p.t, p.v]) },
        ],
      });
    },
  }],
});

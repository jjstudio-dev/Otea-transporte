// Parte web de mar (webApi 1): estado del mar, mareas y valoración de playa y surf de la ubicación.
import { definePlugin } from "/js/plugins.js";

const m = (v, d = 1) => (v == null ? "–" : `${v.toFixed(d)} m`);
const s = (v) => (v == null ? "–" : `${Math.round(v)} s`);
const LEVEL = { bueno: "ok", regular: "warn", malo: "err", flojo: "", "solo expertos": "err" };
const TIDE = { high: "Pleamar", low: "Bajamar" };
const SERIES = { wave_height: "Ola (m)", swell_wave_height: "Mar de fondo (m)", sea_level_height_msl: "Marea (m)" };

/** Flecha fina de corriente marina: apunta hacia donde va el agua. */
function currentArrow() {
  const c = document.createElement("canvas"); c.width = c.height = 32;
  const g = c.getContext("2d"); g.translate(16, 16); g.strokeStyle = "#30d158"; g.fillStyle = "#30d158"; g.lineWidth = 3;
  g.beginPath(); g.moveTo(0, 13); g.lineTo(0, -8); g.stroke();
  g.beginPath(); g.moveTo(0, -14); g.lineTo(7, -5); g.lineTo(-7, -5); g.closePath(); g.fill();
  return c;
}

/** Flecha de oleaje: apunta hacia donde avanza la ola (con el rumbo lo gira el mapa). */
function waveArrow() {
  const c = document.createElement("canvas"); c.width = c.height = 32;
  const g = c.getContext("2d"); g.translate(16, 16); g.fillStyle = "#0a84ff"; g.strokeStyle = "#fff"; g.lineWidth = 1.5;
  g.beginPath(); g.moveTo(0, -14); g.lineTo(9, 2); g.lineTo(3, 2); g.lineTo(3, 13); g.lineTo(-3, 13); g.lineTo(-3, 2); g.lineTo(-9, 2);
  g.closePath(); g.fill(); g.stroke();
  return c;
}

export default definePlugin({
  id: "mar",
  webApi: 1,
  icons: { "wave-arrow": waveArrow, "current-arrow": currentArrow },
  overlays: [{
    id: "oleaje", label: "Oleaje en el litoral (dirección y altura)", defaultOn: false,
    refreshMs: 30 * 60000, attribution: "Open-Meteo Marine",
    load: async ({ api }) => (await api("/x/mar/oleaje/mapa")).data,
    // wave_direction es de dónde viene; la flecha apunta hacia donde va
    mark: (w) => ({ id: w.id, lat: w.lat, lon: w.lon, icon: "wave-arrow", scale: 0.5 + Math.min(w.wave_height, 6) / 8,
      rotation: w.wave_direction == null ? 0 : (w.wave_direction + 180) % 360,
      label: w.grid ? null : `${w.name} · ${m(w.wave_height)}`, labelMaxDistance: 1e6 }),
    pick: (w, { ui, esc, compass }) => ui.show(`<b>${esc(w.name)}</b>
      <dl class="kv"><dt>Ola</dt><dd>${m(w.wave_height)} · ${s(w.wave_period)}</dd>
      <dt>Viene del</dt><dd>${w.wave_direction == null ? "–" : `${compass(w.wave_direction)} (${Math.round(w.wave_direction)}°)`}</dd>
      <dt>Estado</dt><dd>${w.sea_state ? `${esc(w.sea_state.name)} (Douglas ${w.sea_state.grade})` : "–"}</dd></dl>
      <small>Previsión de modelo (ECMWF WAM), no una medida. No apto para navegación.</small>`),
    status: (rows) => (rows.length ? `${rows.length} puntos` : null),
  }, {
    id: "corrientes", label: "Corrientes marinas (hacia dónde va el agua)", defaultOn: false,
    refreshMs: 30 * 60000, attribution: "Open-Meteo Marine",
    load: async ({ api }) => (await api("/x/mar/oleaje/mapa")).data.filter((w) => w.current_ms != null && w.current_direction != null),
    // current_direction ya es hacia dónde va, a diferencia de wave_direction
    mark: (w) => ({ id: `c-${w.id}`, lat: w.lat, lon: w.lon, icon: "current-arrow", rotation: w.current_direction,
      scale: 0.4 + Math.min(w.current_ms, 1.5) / 2, label: null }),
    pick: (w, { ui, esc, compass }) => ui.show(`<b>Corriente · ${esc(w.name)}</b>
      <dl class="kv"><dt>Velocidad</dt><dd>${(w.current_ms * 1.944).toFixed(1)} nudos</dd>
      <dt>Hacia el</dt><dd>${esc(compass(w.current_direction))} (${Math.round(w.current_direction)}°)</dd></dl>
      <small>Previsión de modelo, no una medida. No apto para navegación.</small>`),
    status: (rows) => (rows.length ? `${rows.length} puntos` : null),
  }],
  widgets: [{
    id: "mar",
    title: "Mar · oleaje y mareas",
    category: "mar",
    span: 7,
    order: 12,
    pages: ["panel", "ficha"],
    async render(el, { api, esc, compass, fmtTime, chart, timeAxis, valueAxis, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Añade una ubicación.</div>`; return; }
      const d = (await api(`/x/mar/${encodeURIComponent(location.id)}`)).data;
      if (d.status === "no_coast") { el.innerHTML = `<div class="empty">Ubicación de interior: sin datos de mar.</div>`; return; }
      if (d.status !== "ok") { el.innerHTML = `<div class="empty">Sin datos de mar todavía (se piden cada 3 h).</div>`; return; }
      const n = d.now, tz = location.timezone;
      const dir = (deg) => (deg == null ? "" : ` del ${compass(deg)}`);
      const rating = (label, r) => (r ? `<span class="pill ${LEVEL[r.level] ?? ""}" title="${esc((r.reasons || []).join(", "))}">${label}: ${esc(r.level)}</span>` : "");
      const facts = [
        ["Ola", `${m(n.wave_height)} · ${s(n.wave_period)}${dir(n.wave_direction)}`],
        ["Mar de viento", `${m(n.wind_wave_height)} · ${s(n.wind_wave_period)}`],
        ["Mar de fondo", `${m(n.swell_wave_height)} · ${s(n.swell_wave_period)}${dir(n.swell_wave_direction)}`],
        n.secondary_swell_wave_height ? ["Fondo secundario", `${m(n.secondary_swell_wave_height)} · ${s(n.secondary_swell_wave_period)}${dir(n.secondary_swell_wave_direction)}`] : null,
        ["Agua", n.sea_surface_temperature == null ? "–" : `${n.sea_surface_temperature.toFixed(1)} °C`],
        // La dirección de la corriente es hacia dónde va (la del oleaje, de dónde viene)
        ["Corriente", n.ocean_current_velocity == null ? "–" : `${(n.ocean_current_velocity * 1.944).toFixed(1)} nudos hacia el ${compass(n.ocean_current_direction)}`],
      ].filter(Boolean);
      el.innerHTML = `<div class="row" style="gap:16px;align-items:baseline;flex-wrap:wrap">
          <span class="big">${m(n.wave_height)}</span>
          <span>${d.sea_state ? `Mar ${esc(d.sea_state.name)} (Douglas ${d.sea_state.grade})` : ""}</span>
          ${rating("Playa", d.beach)} ${rating("Surf", d.surf)}</div>
        <dl class="kv">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
        ${d.tides.length ? `<table aria-label="Próximas mareas"><thead><tr><th>Marea</th><th>Hora</th><th>Altura</th></tr></thead>
          <tbody>${d.tides.map((t) => `<tr><td>${TIDE[t.type]}</td><td>${esc(fmtTime(t.t, tz))}</td><td>${m(t.h, 2)}</td></tr>`).join("")}</tbody></table>` : ""}
        <div class="chart"></div>
        <div class="attr">Open-Meteo Marine (ECMWF WAM y modelos de marea) · valoraciones de playa y surf estimadas · no apto para navegación</div>`;
      chart(el.querySelector(".chart"), {
        xAxis: timeAxis(),
        yAxis: [valueAxis("Ola (m)", { scale: false, min: 0 }), valueAxis("Marea (m)", { splitLine: { show: false } })],
        series: Object.entries(SERIES).map(([v, name]) => ({
          name, type: "line", showSymbol: false, data: d.series[v] || [],
          yAxisIndex: v === "sea_level_height_msl" ? 1 : 0, lineStyle: v === "sea_level_height_msl" ? { type: "dashed" } : undefined,
          markLine: v === "wave_height" ? { symbol: "none", silent: true, label: { formatter: "ahora" },
                                           data: [{ xAxis: new Date().toISOString() }] } : undefined,
        })),
      });
    },
  }],
});

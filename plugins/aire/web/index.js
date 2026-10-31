// Parte web de aire (webApi 1): capa «Calidad del aire (modelo CAMS)» del mapa, con el índice europeo por colores.
import { definePlugin } from "/js/plugins.js";

const num = (v, d = 0) => (v == null ? "–" : Number(v).toLocaleString("es-ES", { maximumFractionDigits: d }));
const LEGEND = [["Buena", "#50f0e6"], ["Razonable", "#50ccaa"], ["Moderada", "#f0e641"], ["Mala", "#ff5050"],
  ["Muy mala", "#960032"], ["Extremadamente mala", "#7d2181"]];
const HOURS = [[0, "Ahora"], [12, "+12 h"], [24, "+24 h"], [48, "+48 h"], [72, "+72 h"]];
let offset = 0;                 // horas desde ahora que enseña la capa

export default definePlugin({
  id: "aire",
  webApi: 1,
  widgets: [],
  overlays: [{
    id: "aire",
    label: "Calidad del aire (modelo CAMS)",
    defaultOn: false,
    refreshMs: 1800000,
    attribution: () => "Modelo CAMS (Copernicus) vía Open-Meteo · no es una medición",
    load: async (ctx) => {
      try { return (await ctx.api(`/x/aire/mapa?offset_h=${offset}`)).data.locations; } catch (e) {
        ctx.toast?.("No se pudo cargar la calidad del aire. Se reintenta en unos minutos."); return [];
      }
    },
    controls(el, ctx) {
      el.innerHTML = `<label class="muted">Hora <select data-h>${HOURS.map(([h, t]) =>
        `<option value="${h}" ${h === offset ? "selected" : ""}>${t}</option>`).join("")}</select></label>
        <div style="margin-top:6px;font-size:11px;line-height:1.7">${LEGEND.map(([t, c]) =>
          `<div><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${c};margin-right:6px"></span>${t}</div>`).join("")}
        <i>Modelo, no medición.</i></div>`;
      el.querySelector("[data-h]").addEventListener("change", (e) => { offset = Number(e.target.value); ctx.refresh(); });
    },
    mark: (p) => ({ id: p.id, lon: p.lon, lat: p.lat, alt_m: 0, color: p.band.color, size: 11,
      label: p.aqi != null ? `${p.name} · ${p.aqi}` : p.name, labelMaxDistance: 2e5 }),
    pick: (p, ctx) => ctx.ui.show(`<b>${ctx.esc(p.name)}</b><br>
      <span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${ctx.esc(p.band.color)}"></span>
      <b>${ctx.esc(p.band.label)}</b>${p.aqi != null ? ` · índice europeo ${num(p.aqi)}` : ""}<br>
      PM2,5 ${num(p.pm2_5, 1)} · PM10 ${num(p.pm10, 1)} · NO₂ ${num(p.no2, 1)} · O₃ ${num(p.o3, 1)} µg/m³<br>
      <small><b>Modelo CAMS, no una medición.</b> Calculado para las ${ctx.esc(p.valid_at.slice(11, 16))} UTC.</small>`),
    status: (items) => `${items.length} lugares · modelo, no medición`,
  }],
});

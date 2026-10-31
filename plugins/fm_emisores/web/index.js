// Parte web de fm_emisores (webApi 1): emplazamientos de emisores de FM (Ministerio) como capa del mapa y lista de los más cercanos.
import { definePlugin } from "/js/plugins.js";

const NOTE = "Ministerio para la Transformación Digital · FM local y municipal. Directorio: sin nombre de emisora; puede tener años.";
const kw = (w) => (w == null ? "–" : w >= 1000 ? `${(w / 1000).toLocaleString("es-ES", { maximumFractionDigits: 1 })} kW` : `${Math.round(w)} W`);
const freqs = (s, esc) => s.frequencies.map((f) => `${esc(f.mhz.toFixed(1))} MHz <small>(${kw(f.erp_w)})</small>`).join(" · ");
const color = (w) => (w >= 5000 ? "#b91c1c" : w >= 1000 ? "#c2410c" : w >= 200 ? "#a16207" : "#4d7c0f");

export default definePlugin({
  id: "fm-emisores",
  webApi: 1,
  widgets: [{
    id: "cerca",
    title: "Emisores de FM cerca",
    category: "tiempo",
    span: 6,
    order: 44,
    pages: ["ficha"],
    async render(el, { api, esc, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      const rows = (await api(`/x/fm-emisores/emisores?location_id=${encodeURIComponent(location.id)}&radius_km=40&limit=6`)).data;
      if (!rows.length) { el.innerHTML = `<div class="empty">No hay emisores de FM local o municipal a menos de 40 km.</div>`; return; }
      el.innerHTML = `<ul class="list">${rows.map((s) => `<li><b>${esc(s.locality)}</b>
        <span class="muted">${esc(s.province)} · a ${s.distance_km < 1 ? "menos de 1" : Math.round(s.distance_km)} km${s.altitude_m == null ? "" : ` · ${Math.round(s.altitude_m)} m`}</span><br>
        ${freqs(s, esc)}</li>`).join("")}</ul><div class="attr">${NOTE}</div>`;
    },
  }],
  overlays: [{
    id: "emisores",
    label: "Emisores de FM (local y municipal)",
    defaultOn: false,
    refreshMs: 86400000,
    attribution: () => "Ministerio para la Transformación Digital",
    load: async (ctx) => {
      try {
        const r = await ctx.api("/x/fm-emisores/emisores?limit=5000");
        return r.meta.layer_enabled === false ? Object.assign([], { hidden: true }) : r.data;
      } catch (e) {
        ctx.toast?.("No se pudo cargar el directorio de emisores FM."); return [];
      }
    },
    mark: (s) => ({ id: s.id, lon: s.lon, lat: s.lat, alt_m: 0, color: color(s.max_erp_w), size: 5, label: s.locality, labelMaxDistance: 3e4 }),
    pick: (s, ctx) => ctx.ui.show(`<b>${ctx.esc(s.locality)}</b> <small>${ctx.esc(s.province)}${s.altitude_m == null ? "" : ` · ${Math.round(s.altitude_m)} m`}</small><br>
      ${freqs(s, ctx.esc)}<br><small>${NOTE}</small>`),
    status: (items) => (items.hidden ? "oculta en Ajustes → Addons → Emisores de FM" : `${items.length} emplazamientos de FM`),
  }],
});

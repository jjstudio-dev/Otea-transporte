// Parte web de astro (webApi 1): widget "Cielo" en el Panel para la ubicación seleccionada.
import { definePlugin } from "/js/plugins.js";

const hm = (iso, tz) => (iso ? new Date(iso).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", timeZone: tz }) : "—");
const dur = (s) => (s == null ? "—" : `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`);
const day = (iso, tz) => new Date(iso).toLocaleDateString("es-ES", { weekday: "short", day: "numeric", month: "short", timeZone: tz });

export default definePlugin({
  id: "astro",
  webApi: 1,
  widgets: [{
    id: "sky",
    title: "Cielo · Sol, Luna y pasos de la ISS",
    category: "cielo",
    span: 6,
    order: 35,
    async render(el, { api, qs, esc, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      let sky;
      try {
        sky = (await api(`/x/astro/sun-moon${qs({ location_id: location.id })}`)).data;
      } catch (err) {
        el.innerHTML = `<div class="empty">${esc(err.message || "Efeméride aún no disponible")}</div>`;
        return;
      }
      const d = sky.days[0];
      const tz = d.timezone;
      const tw = d.twilight || {};
      let passes = [];
      try { passes = (await api(`/x/astro/passes${qs({ location_id: location.id, hours: 72, visible_only: true })}`)).data; } catch { /* sin TLE */ }
      const sun = d.sun.polar ? `<span class="muted">${esc(d.sun.polar)} polar</span>`
        : `↑ <b>${hm(d.sun.rise, tz)}</b> · ↓ <b>${hm(d.sun.set, tz)}</b> <span class="muted">(${dur(d.sun.day_length_s)} de luz)</span>`;
      const phases = sky.moon_phases.slice(0, 2).map((p) => `${esc(p.phase)} ${day(p.at, tz)}`).join(" · ");
      const rows = passes.slice(0, 4).map((p) =>
        `<tr><td>${day(p.rise, tz)} ${hm(p.rise, tz)}</td><td>${p.max_elevation_deg.toFixed(0)}°</td><td>${p.azimuth_deg.toFixed(0)}°</td></tr>`).join("");
      el.innerHTML = `
        <div>☀️ ${sun}</div>
        <div class="muted">Crepúsculo civil ${hm(tw.civil_dawn, tz)} – ${hm(tw.civil_dusk, tz)} · astronómico ${hm(tw.astronomical_dawn, tz)} – ${hm(tw.astronomical_dusk, tz)}</div>
        <div>🌙 ${esc(d.moon.phase)} (${Math.round(d.moon.illuminated * 100)} %) · ↑ ${hm(d.moon.rise, tz)} · ↓ ${hm(d.moon.set, tz)}</div>
        <div class="muted">Próximas fases: ${phases}</div>
        <h4>Pasos visibles de la ISS (72 h)</h4>
        ${rows ? `<table class="mini"><tr><th>Hora</th><th>Altura máx.</th><th>Acimut</th></tr>${rows}</table>`
               : `<div class="empty">Ningún paso visible a simple vista en las próximas 72 h.</div>`}
        <div class="attr">Cálculo local (skyfield, JPL DE421) · TLE de CelesTrak</div>`;
    },
  }],
});

// Parte web de nhc (webApi 1): capa de ciclones con cono y trayectoria, y paso más cercano a tu ubicación.
import { definePlugin } from "/js/plugins.js";

const COLOR = { HU: "#ff2d55", TS: "#ff9f0a", STS: "#ff9f0a", TD: "#bf5af2", SD: "#bf5af2" };
const color = (code) => COLOR[code] || "#bf5af2";
const when = (iso) => new Date(iso).toLocaleString("es-ES", { weekday: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const kmh = (ms) => (ms == null ? "–" : `${Math.round(ms * 3.6)} km/h`);

export default definePlugin({
  id: "nhc",
  webApi: 1,
  overlays: [{
    id: "storms", label: "Ciclones tropicales (cono y trayectoria NHC)", defaultOn: true, refreshMs: 15 * 60000,
    attribution: "NOAA NHC",
    // Cada ciclón va seguido de un punto por cada posición prevista (con plazo y viento), como en God's Eye View.
    load: async ({ api, qs }) => (await api(`/events${qs({ sources: "nhc", types: "tropical_cyclone",
      from: new Date(Date.now() - 12 * 3600e3).toISOString() })}`)).features.map((f) => f.properties)
      .flatMap((s) => [s, ...(s.properties?.track || []).slice(1).map((t) => ({ ...s, forecast: t }))]),
    mark: (s) => s.forecast
      ? { lon: s.forecast.lon, lat: s.forecast.lat, color: color(s.properties?.code), size: 6,
          label: `+${s.forecast.tau_h} h · ${kmh(s.forecast.wind_ms)}`, labelMaxDistance: 3e6 }
      : { lon: s.properties?.track?.[0]?.lon ?? null, lat: s.properties?.track?.[0]?.lat ?? null,
          color: color(s.properties?.code), size: 12, label: s.title, labelMaxDistance: 8e6 },
    shapes: (storms) => storms.filter((s) => !s.forecast).flatMap((s) => {
      const p = s.properties || {};
      const out = [];
      if (p.cone?.coordinates?.[0]) out.push({ type: "polygon", coords: p.cone.coordinates[0], color: color(p.code), fill: 0.15 });
      if (p.track?.length > 1) out.push({ type: "line", coords: p.track.map((t) => [t.lon, t.lat]), color: "#ffffff", width: 2 });
      return out;
    }),
    pick: (s, { ui, esc, fmtTime }) => {
      const p = s.properties || {};
      const rows = (p.track || []).map((t) => `<tr><td>+${t.tau_h} h</td><td>${esc(when(t.t))}</td><td>${kmh(t.wind_ms)}</td></tr>`).join("");
      ui.show(`<b>${esc(s.title)}</b><div class="muted">${esc(p.classification || "")} · aviso ${esc(p.advisory || "–")}
        · ${esc(fmtTime(s.updated_at || s.started_at))}</div>
        <dl class="kv"><dt>Viento máximo</dt><dd>${kmh(s.magnitude)}</dd><dt>Presión</dt><dd>${esc(p.pressure_hpa || "–")} hPa</dd></dl>
        ${rows ? `<table aria-label="Trayectoria prevista"><thead><tr><th>Plazo</th><th>Hora</th><th>Viento</th></tr></thead><tbody>${rows}</tbody></table>` : ""}
        ${s.url ? `<p><a href="${esc(s.url)}" target="_blank" rel="noopener">Aviso público del NHC</a></p>` : ""}
        <small>El cono indica por dónde puede pasar el centro (2 de cada 3 veces); los efectos llegan más lejos.</small>`);
    },
    status: (storms) => {
      const n = storms.filter((s) => !s.forecast).length;
      return n ? `${n} ciclones activos` : null;
    },
  }],
  widgets: [{
    id: "approach",
    title: "Ciclones tropicales · paso más cercano",
    category: "riesgos",
    span: 6,
    order: 25,
    pages: ["panel", "riesgos"],
    async render(el, { api, qs, esc, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      const rows = (await api(`/x/nhc/approach${qs({ location_id: location.id })}`)).data;
      if (!rows.length) { el.innerHTML = `<div class="empty">No hay ciclones tropicales activos (NHC: Atlántico y Pacífico este y central).</div>`; return; }
      el.innerHTML = `<ul class="list">${rows.map((r) => `<li>
          <b>${esc(r.title)}</b> <span class="muted">${esc(r.classification || "")}</span><br>
          ahora a ${Math.round(r.now_km)} km · paso más cercano a <b>${Math.round(r.closest.distance_km)} km</b> el ${esc(when(r.closest.at))}
          ${r.inside_cone ? `<br><span class="err">${esc(location.name)} está dentro del cono de previsión</span>`
            : r.within_watch_radius ? `<br><span class="warn">Dentro de tu radio de vigilancia (${location.watch_radius_km} km)</span>` : ""}
        </li>`).join("")}</ul>
        <div class="attr">NOAA NHC · cálculo propio sobre la trayectoria y el cono oficiales; no es un aviso oficial</div>`;
    },
  }],
});

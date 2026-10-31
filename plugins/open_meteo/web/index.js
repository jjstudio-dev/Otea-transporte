// Parte web de open-meteo (webApi 1): widget de aire, polvo, UV y polen (CAMS) en el Panel.
// Cada magnitud tiene su pestaña y su eje: el cero es un dato válido y la falta de dato se ve.
// Segundo widget: inestabilidad (CAPE) por modelo, con su unidad y sin convertirla en aviso oficial.
import { definePlugin } from "/js/plugins.js";

const KEY = "dt.open-meteo.aire.grupo";      // pestaña elegida en este dispositivo
const GROUPS = [
  { id: "aqi", label: "Índice", unit: "", vars: { european_aqi: "Índice europeo de calidad del aire" },
    note: "0–20 bueno · 20–40 aceptable · 40–60 moderado · 60–80 malo · 80–100 muy malo · más de 100 extremo" },
  { id: "gases", label: "Partículas y gases", unit: "µg/m³", vars: { pm2_5: "PM2,5", pm10: "PM10", nitrogen_dioxide: "NO₂",
    ozone: "O₃", dust: "Polvo" } },
  { id: "uv", label: "UV", unit: "", vars: { uv_index: "Índice UV" }, note: "Índice UV de cielo despejado de CAMS; 8 o más es muy alto" },
  { id: "polen", label: "Polen", unit: "granos/m³", vars: { birch_pollen: "Abedul", alder_pollen: "Aliso", mugwort_pollen: "Artemisa",
    ragweed_pollen: "Ambrosía", grass_pollen: "Gramíneas", olive_pollen: "Olivo" },
    note: "El polen solo se modela en Europa y en temporada; fuera de ella, la fuente no da dato" },
];
const ALL = GROUPS.flatMap((g) => Object.keys(g.vars));

// Categorías habituales de CAPE (J/kg); orientativas, no un aviso oficial
const CAPE_LEVEL = (v) => (v >= 2500 ? "extrema" : v >= 1000 ? "fuerte" : v >= 300 ? "moderada" : "débil o nula");
const MODEL_NAME = { best_match: "Mejor modelo", ecmwf_ifs025: "ECMWF IFS", icon_seamless: "ICON", icon_eu: "ICON-EU",
  gfs_seamless: "GFS", meteofrance_seamless: "Météo-France", arome_france: "AROME", arpege_europe: "ARPEGE" };

function get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }
function set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* sin almacenamiento */ } }

export default definePlugin({
  id: "open-meteo",
  webApi: 1,
  widgets: [{
    id: "air",
    title: "Aire, polvo, UV y polen (CAMS)",
    category: "aire",
    span: 5,
    order: 10,
    async render(el, { api, qs, esc, chart, timeAxis, valueAxis, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Añade una ubicación.</div>`; return; }
      const data = (await api(`/weather/forecast${qs({ location_id: location.id, models: "cams",
                                                         variables: ALL.join(","), hours: 96 })}`)).data;
      const cams = data.models.cams;
      if (!cams) { el.innerHTML = `<div class="empty">Sin datos de aire todavía.</div>`; return; }
      // Un valor 0 es un dato; solo null/ausente cuenta como «sin dato»
      const has = (v) => (cams.series[v] || []).some((p) => p[1] != null);
      const withData = (g) => Object.keys(g.vars).filter(has);
      const chosen = get(KEY, "aqi");
      const cur = GROUPS.find((g) => g.id === chosen) || GROUPS[0];
      const names = withData(cur);
      el.innerHTML = `<div role="tablist" aria-label="Magnitud" class="row" style="gap:6px;flex-wrap:wrap;margin-bottom:8px">
          ${GROUPS.map((g) => `<button type="button" role="tab" data-g="${g.id}" aria-selected="${g.id === cur.id}"
            class="${g.id === cur.id ? "on" : ""}" style="${g.id === cur.id ? "font-weight:600;box-shadow:inset 0 -2px 0 currentColor" : ""}">${esc(g.label)}${withData(g).length ? "" : ` <span class="muted" title="Sin datos">·</span>`}</button>`).join("")}</div>
        ${names.length ? `<div class="chart"></div>`
          : `<div class="empty">${esc(cur.label)}: CAMS no da datos para esta ubicación${cur.id === "polen" ? " (fuera de Europa o sin temporada)" : ""}.</div>`}
        ${cur.note ? `<div class="attr">${esc(cur.note)}</div>` : ""}`;
      el.querySelectorAll("[data-g]").forEach((b) => b.addEventListener("click", () => { set(KEY, b.dataset.g); this.render(el, { api, qs, esc, chart, timeAxis, valueAxis, location }); }));
      if (!names.length) return;
      chart(el.querySelector(".chart"), {
        tooltip: { trigger: "axis" }, legend: names.length > 1 ? { top: 0 } : undefined,
        xAxis: timeAxis(), yAxis: valueAxis(cur.unit, { min: 0, scale: false }), dataZoom: [{ type: "inside" }],
        series: names.map((v) => ({ name: cur.vars[v], type: "line", showSymbol: false, connectNulls: false,
          data: cams.series[v] })),
      });
    },
  }, {
    id: "cape",
    title: "Inestabilidad · CAPE (modelos)",
    category: "tiempo",
    span: 5,
    order: 11,
    async render(el, { api, qs, esc, chart, timeAxis, valueAxis, fmtTime, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Añade una ubicación.</div>`; return; }
      const data = (await api(`/weather/forecast${qs({ location_id: location.id, variables: "cape", hours: 72 })}`)).data;
      // Un CAPE de 0 es un dato (atmósfera estable); solo null cuenta como «el modelo no lo da». IFS da algún -10: se muestra como 0
      const rows = Object.entries(data.models).map(([m, d]) => [m, (d.series.cape || []).filter((p) => p[1] != null).map((p) => [p[0], Math.max(0, p[1])]), d])
        .filter(([, s]) => s.length);
      if (!rows.length) { el.innerHTML = `<div class="empty">Ningún modelo da CAPE para esta ubicación todavía.</div>`; return; }
      const peak = (s) => s.reduce((a, p) => (p[1] > a[1] ? p : a), s[0]);
      el.innerHTML = `<table><thead><tr><th>Modelo</th><th>Máximo en 72 h</th><th>Cuándo</th><th>Nivel</th></tr></thead><tbody>${rows.map(([m, s]) => {
          const [t, v] = peak(s);
          return `<tr><td>${esc(MODEL_NAME[m] || m)}</td><td><b>${Math.round(v)}</b> J/kg</td><td>${v > 0 ? esc(fmtTime(t, location.timezone)) : "–"}</td><td>${esc(CAPE_LEVEL(v))}</td></tr>`;
        }).join("")}</tbody></table>
        <div class="chart short"></div>
        <div class="attr">CAPE = energía disponible para tormentas convectivas (J/kg): menos de 300 débil · 300–1.000 moderada · 1.000–2.500 fuerte · más de 2.500 extrema.
          Salida de modelo, no una observación ni un aviso oficial: úsalo junto a los avisos de AEMET y MeteoAlarm.</div>`;
      chart(el.querySelector(".chart"), {
        tooltip: { trigger: "axis" }, legend: rows.length > 1 ? { top: 0 } : undefined,
        xAxis: timeAxis(), yAxis: valueAxis("J/kg", { min: 0, scale: false }), dataZoom: [{ type: "inside" }],
        series: rows.map(([m, s]) => ({ name: MODEL_NAME[m] || m, type: "line", showSymbol: false, data: s })),
      });
    },
  }],
});

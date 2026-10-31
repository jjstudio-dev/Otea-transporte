// Parte web de mareografos (webApi 1): nivel del mar medido en el mareógrafo elegido (por defecto, el más cercano).
import { definePlugin } from "/js/plugins.js";

const KEY = "dt.mareografos.estacion";       // código de la estación elegida en este dispositivo
const num = (v, d = 2) => (v == null ? "–" : v.toLocaleString("es-ES", { minimumFractionDigits: d, maximumFractionDigits: d }));
const ago = (s) => (s < 3600 ? `hace ${Math.max(1, Math.round(s / 60))} min` : `hace ${Math.round(s / 3600)} h`);
const ARROW = { subiendo: "↑", bajando: "↓", estable: "→" };

function get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }
function set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* sin almacenamiento */ } }

export default definePlugin({
  id: "mareografos",
  webApi: 1,
  widgets: [{
    id: "nivel",
    title: "Mar · nivel medido",
    category: "mar",
    span: 6,
    order: 41,
    pages: ["panel"],
    async render(el, ctx) {
      const { api, esc, chart, timeAxis, valueAxis, location } = ctx;
      const near = location ? `?lat=${location.lat}&lon=${location.lon}&limit=100` : "";
      const list = (await api(`/x/mareografos/estaciones${near}`)).data;
      if (!list.length) { el.innerHTML = `<div class="empty">Sin mareógrafos con datos.</div>`; return; }
      const saved = get(KEY, null);
      const cur = list.find((s) => s.code === saved) || list[0];
      const d = (await api(`/x/mareografos/estaciones/${encodeURIComponent(cur.code)}`)).data;
      const dist = cur.distance_km != null ? ` · a ${num(cur.distance_km, 0)} km` : "";
      el.innerHTML = `<div class="row" style="gap:24px;align-items:flex-end;flex-wrap:wrap">
          <div><div class="big">${num(d.level_m)} m <span class="${d.trend === "bajando" ? "muted" : ""}" title="${esc(d.trend || "sin tendencia")}">${ARROW[d.trend] || ""}</span></div>
            <div class="muted">${esc(d.name)}${dist} · ${ago(d.age_s)}${d.stale ? " · <b>sin datos recientes</b>" : ""}</div></div>
          <dl class="kv" style="min-width:200px">
            <dt>Tendencia (1 h)</dt><dd>${d.trend_m_h == null ? "–" : `${d.trend_m_h > 0 ? "+" : ""}${num(d.trend_m_h, 2)} m/h`}</dd>
            <dt>Mín. / máx. 24 h</dt><dd>${num(d.min_24h)} / ${num(d.max_24h)} m</dd></dl>
          <label style="margin-left:auto">Estación <select data-est>${list.map((s) =>
            `<option value="${esc(s.code)}" ${s.code === cur.code ? "selected" : ""}>${esc(s.name)}${s.stale ? " (sin datos recientes)" : ""}</option>`).join("")}</select></label></div>
        <div class="chart short mar-chart"></div>
        <div class="attr">Sensor ${esc(d.sensor)} · medido, no previsto; el cero es el de cada estación y el dato no tiene control de calidad.
          No apto para navegación. <a href="${esc(d.link)}" target="_blank" rel="noopener">Estación en la COI/UNESCO</a> · VLIZ / IOC-UNESCO (uso no comercial)</div>`;
      el.querySelector("[data-est]").addEventListener("change", (e) => { set(KEY, e.target.value); this.render(el, ctx); });
      chart(el.querySelector(".mar-chart"), {
        xAxis: timeAxis(), yAxis: valueAxis("m", { scale: true }),
        series: [{ name: d.name, type: "line", showSymbol: false, areaStyle: { opacity: 0.15 },
          data: d.series }],
      });
    },
  }],
});

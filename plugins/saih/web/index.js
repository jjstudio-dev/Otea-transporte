// Parte web de saih (webApi 1): ríos, ramblas, lluvia y embalses cercanos en tiempo real, y capa del mapa.
import { definePlugin } from "/js/plugins.js";

// Colores concretos para el mapa y la gráfica (Cesium y ECharts no leen variables CSS); en HTML, los tokens --lvl-*
const COLOR = { green: "#34c759", yellow: "#ffcc00", orange: "#ff9500", red: "#ff3b30", none: "#8e8e93" };
const LABEL = { green: "normal", yellow: "amarillo", orange: "naranja", red: "rojo" };
const CLS = { yellow: "warn", orange: "warn", red: "err", green: "ok" };
const n1 = (v) => (v == null ? "–" : (Math.abs(v) < 0.05 ? 0 : v).toLocaleString("es-ES", { maximumFractionDigits: 1 }));
const RANK = { red: 3, orange: 2, yellow: 1 };
const SHOWN = 8;
const hhmm = (iso, fmtTime, tz) => (iso ? fmtTime(iso, tz, { hour: "2-digit", minute: "2-digit" }) : "–");

function gaugeState(g) {
  if (g.state === "error") return `<span class="pill err">error de medición</span>`;
  if (g.state === "stale") return `<span class="pill">sin dato actual</span>`;
  if (!g.level) return `<span class="pill">sin umbrales</span>`;
  return `<span class="pill ${CLS[g.level]} lvl-${g.level}"><span class="dot ${g.level}"></span> ${LABEL[g.level]}</span>`;
}

function banner(d, esc) {
  const hot = [...d.gauges, ...d.rain, ...d.reservoirs].filter((x) => x.level && x.level !== "green");
  const silent = d.gauges.filter((g) => g.state !== "ok");
  if (!hot.length) {
    return `<div class="ok" style="margin-bottom:8px">Sin umbrales superados a menos de ${d.radius_km} km.${
      silent.length ? ` <span class="muted">${silent.length} aforo(s) sin dato actual.</span>` : ""}</div>`;
  }
  const worst = hot.reduce((a, b) => (["yellow", "orange", "red"].indexOf(b.level) > ["yellow", "orange", "red"].indexOf(a.level) ? b : a));
  return `<div class="card" style="border:2px solid var(--lvl-${worst.level});padding:8px;margin-bottom:8px">
    <b class="${CLS[worst.level]}">Atención: ${hot.length} estación(es) en umbral</b> · la más grave, ${esc(worst.name)} (${LABEL[worst.level]}).
    <div class="muted">Datos provisionales del SAIH. Sigue los avisos oficiales y el 112.</div></div>`;
}

async function drawChart(el, g, { api, chart, timeAxis, valueAxis }) {
  const s = (await api(`/x/saih/serie/${encodeURIComponent(g.id)}?hours=48`)).data;
  if (!s.points.length) { el.innerHTML = `<div class="empty">Aún no hay historial de ${g.name} (se guarda cada 5 min).</div>`; return; }
  el.innerHTML = `<div class="chart short"></div>`;
  const th = g.thresholds_m3s;
  chart(el.firstElementChild, {
    xAxis: timeAxis(), yAxis: valueAxis("m³/s", { min: 0 }),
    series: [{ name: g.name, type: "line", showSymbol: false, data: s.points, step: "end",
      markLine: th ? { symbol: "none", silent: true, data: [
        { yAxis: th[0], lineStyle: { color: COLOR.yellow }, label: { formatter: "amarillo" } },
        { yAxis: th[1], lineStyle: { color: COLOR.orange }, label: { formatter: "naranja" } },
        { yAxis: th[2], lineStyle: { color: COLOR.red }, label: { formatter: "rojo" } }] } : undefined }],
  });
}

export default definePlugin({
  id: "saih",
  webApi: 1,
  widgets: [{
    id: "rios",
    title: "Ríos, ramblas y embalses · SAIH en tiempo real",
    category: "agua",
    span: 12,
    order: 3,
    refreshMs: 300000,                    // el SAIH publica cada 5 min
    pages: ["panel", "riesgos"],
    async render(el, ctx) {
      const { api, qs, esc, fmtTime, location } = ctx;
      if (!location) { el.innerHTML = `<div class="empty">Añade una ubicación.</div>`; return; }
      const d = (await api(`/x/saih/cercanas${qs({ location_id: location.id })}`)).data;
      if (!d.gauges.length && !d.rain.length && !d.reservoirs.length) {
        el.innerHTML = `<div class="empty">No hay estaciones del SAIH Júcar a menos de ${d.radius_km} km de ${esc(location.name)}.
          De momento solo está la cuenca del Júcar.</div>`;
        return;
      }
      const tz = location.timezone;
      // Primero lo que está en aviso, después lo más cercano; el resto, plegado
      const gauges = [...d.gauges].sort((a, b) => (RANK[b.level] || 0) - (RANK[a.level] || 0) || a.distance_km - b.distance_km);
      const row = (g, i) => `<tr data-g="${i}" style="cursor:pointer">
          <td>${esc(g.name)}<div class="muted">${esc(g.variable || "")}</div></td><td>${Math.round(g.distance_km)}</td>
          <td><b>${n1(g.flow_m3s)}</b></td><td>${gaugeState(g)}</td>
          <td class="muted">${g.thresholds_m3s ? g.thresholds_m3s.map((t) => n1(t)).join(" / ") : "–"}</td>
          <td>${hhmm(g.observed_at, fmtTime, tz)}</td></tr>`;
      const head = `<thead><tr><th>Estación</th><th>km</th><th>Caudal</th><th>Estado</th><th>Umbrales</th><th>Hora</th></tr></thead>`;
      const rain = [...d.rain].sort((a, b) => (b.lluvia_1h ?? 0) - (a.lluvia_1h ?? 0) || (b.lluvia_24h ?? 0) - (a.lluvia_24h ?? 0)).slice(0, 8);
      el.innerHTML = `${banner(d, esc)}
        <h3>Caudales (m³/s) <span class="muted" style="font-weight:400">· pulsa una fila para ver las últimas 48 h</span></h3>
        <div style="overflow-x:auto"><table aria-label="Aforos cercanos">${head}<tbody>${gauges.slice(0, SHOWN).map(row).join("")}</tbody></table></div>
        ${gauges.length > SHOWN ? `<details><summary>Ver los otros ${gauges.length - SHOWN} aforos</summary><div style="overflow-x:auto">
          <table aria-label="Más aforos">${head}<tbody>${gauges.slice(SHOWN).map((g, i) => row(g, i + SHOWN)).join("")}</tbody></table></div></details>` : ""}
        <div class="saih-chart"></div>
        ${rain.length ? `<h3>Lluvia (mm) · pluviómetros cercanos con más lluvia</h3><div style="overflow-x:auto"><table aria-label="Lluvia cercana">
          <thead><tr><th>Pluviómetro</th><th>km</th><th>1 h</th><th>4 h</th><th>12 h</th><th>24 h</th></tr></thead>
          <tbody>${rain.map((p) => `<tr><td>${esc(p.name)}${p.level && p.level !== "green" ? ` ${gaugeState(p)}` : ""}${p.state !== "ok" ? ` <span class="pill">sin dato actual</span>` : ""}</td>
          <td>${Math.round(p.distance_km)}</td><td><b>${n1(p.lluvia_1h)}</b></td><td>${n1(p.lluvia_4h)}</td><td>${n1(p.lluvia_12h)}</td>
          <td>${n1(p.lluvia_24h)}</td></tr>`).join("")}</tbody></table></div>` : ""}
        ${d.reservoirs.length ? `<h3>Embalses</h3><div style="overflow-x:auto"><table aria-label="Embalses cercanos"><thead><tr><th>Embalse</th><th>km</th>
          <th>Lleno</th><th>Hasta vertido</th><th>Entra / sale (m³/s)</th></tr></thead><tbody>${d.reservoirs.map((e) => `<tr>
          <td>${esc(e.name)}${e.level && e.level !== "green" ? ` ${gaugeState(e)}` : ""}</td><td>${Math.round(e.distance_km)}</td>
          <td>${e.percent == null ? "–" : `${n1(e.percent)} %`}</td><td>${e.margin_m == null ? "–" : `${n1(e.margin_m)} m`}</td>
          <td>${n1(e.inflow_m3s)} / ${n1(e.outflow_m3s)}</td></tr>`).join("")}</tbody></table></div>` : ""}
        <div class="attr">SAIH Júcar · Confederación Hidrográfica del Júcar · datos provisionales cada 5 min, sin depurar ·
          umbrales de caudal oficiales; los de lluvia, orientativos · no sustituye a AEMET, a la CHJ ni al 112</div>`;
      const box = el.querySelector(".saih-chart");
      el.querySelectorAll("tr[data-g]").forEach((tr) => {
        tr.onclick = () => drawChart(box, gauges[Number(tr.dataset.g)], ctx).catch((e) => {
          box.innerHTML = `<span class="err">${esc(e.message)}</span>`; });
      });
      const alarmed = gauges.find((g) => RANK[g.level]);
      if (alarmed) await drawChart(box, alarmed, ctx).catch(() => { box.innerHTML = ""; });
    },
  }],
  overlays: [{
    id: "estaciones",
    label: "Ríos y embalses (SAIH)",
    defaultOn: false,
    refreshMs: 300000,
    attribution: "SAIH Júcar (CHJ)",
    load: async (ctx) => {
      const d = (await ctx.api("/x/saih/estaciones")).data;
      return [...d.gauges, ...d.reservoirs].filter((x) => x.lat != null);
    },
    mark: (x) => ({ lon: x.lon, lat: x.lat, alt_m: 0, size: x.kind === "reservoir" ? 9 : 7,
                    color: COLOR[x.state === "ok" ? (x.level || "none") : "none"], label: x.name, labelMaxDistance: 1.5e5 }),
    pick: (x, ctx) => ctx.ui.show(`<b>${ctx.esc(x.name)}</b><br>${x.kind === "reservoir"
      ? `${n1(x.percent)} % lleno · a ${n1(x.margin_m)} m de la cota de vertido`
      : `${n1(x.flow_m3s)} m³/s${x.thresholds_m3s ? ` · umbrales ${x.thresholds_m3s.join(" / ")}` : ""}`}
      ${x.state !== "ok" ? "<br>sin dato actual" : ""}`),
    status: (items) => `${items.filter((x) => x.level && x.level !== "green").length} en umbral de ${items.length}`,
  }],
});

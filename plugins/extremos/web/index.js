// Parte web de extremos (webApi 1): los próximos 7 días frente a lo normal (1991-2020) de la ubicación.
import { definePlugin } from "/js/plugins.js";

const LVL = { yellow: "amarillo", orange: "naranja", red: "rojo" };

export default definePlugin({
  id: "extremos",
  webApi: 1,
  widgets: [{
    id: "proximos",
    title: "Próximos días frente a lo normal",
    category: "tiempo",
    span: 6,
    order: 9,
    pages: ["panel"],
    async render(el, { api, esc, fmtTime, chart, timeAxis, valueAxis, fmtTemp, tempUnit, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Añade una ubicación.</div>`; return; }
      const d = (await api(`/x/extremos/${encodeURIComponent(location.id)}`)).data;
      if (d.status === "no_climate") { el.innerHTML = `<div class="empty">Calculando la climatología (el histórico desde 1940 se descarga al añadir la ubicación).</div>`; return; }
      if (d.status !== "ok") { el.innerHTML = `<div class="empty">Sin previsión diaria todavía.</div>`; return; }
      const t = (c) => (c == null ? null : Number(fmtTemp(c, 1)));
      const eps = d.episodes.length
        ? `<ul class="list">${d.episodes.map((e) => `<li><span class="dot ${e.level}"></span> <b>${esc(e.kind === "heat" ? "Calor anómalo" : e.kind === "cold" ? "Frío anómalo"
            : e.kind === "frost" ? "Helada poco habitual" : e.kind === "torrid_nights" ? "Noches tórridas" : "Noches tropicales")}</b>
            <span class="pill">previsión</span> ${e.days} día(s) desde el ${esc(fmtTime(`${e.start}T12:00:00Z`, "UTC", { weekday: "short", day: "numeric" }))} · ${LVL[e.level]}</li>`).join("")}</ul>`
        : `<div class="muted"><span class="dot green"></span> Nada fuera de lo normal en los próximos 7 días.</div>`;
      el.innerHTML = `${eps}<div class="chart short"></div>
        <div class="attr">Banda: percentiles 5–95 de cada fecha en 1991-2020 (ERA5). Cálculo propio; los avisos oficiales son los de AEMET.</div>`;
      const x = (r) => `${r.date}T12:00:00Z`;
      chart(el.querySelector(".chart"), {
        xAxis: timeAxis(), yAxis: valueAxis(tempUnit()),
        series: [
          { name: "Mínima normal (p5)", type: "line", showSymbol: false, lineStyle: { opacity: 0 }, stack: "band", data: d.days.map((r) => [x(r), t(r.p5_min)]) },
          { name: "Banda normal", type: "line", showSymbol: false, lineStyle: { opacity: 0 }, areaStyle: { opacity: 0.15 }, stack: "band",
            data: d.days.map((r) => [x(r), r.p95_max == null || r.p5_min == null ? null : t(r.p95_max) - t(r.p5_min)]) },
          { name: "Máxima prevista", type: "line", data: d.days.map((r) => [x(r), t(r.max)]) },
          { name: "Mínima prevista", type: "line", data: d.days.map((r) => [x(r), t(r.min)]) },
        ],
      });
    },
  }],
});

// Parte web de swpc (webApi 1): widget de clima espacial en el Panel: Kp, viento solar,
// campo magnético interplanetario y rayos X, cada uno con su unidad y su eje.
import { definePlugin } from "/js/plugins.js";

const KEY = "dt.swpc.pestana";               // pestaña elegida en este dispositivo
const LEVEL = (kp) => (kp >= 7 ? "tormenta fuerte" : kp >= 5 ? "tormenta geomagnética" : kp >= 4 ? "activo" : "tranquilo");
// Clase de fulguración por el flujo de rayos X de 0,1–0,8 nm (W/m²)
const FLARE = (f) => (f >= 1e-4 ? "X" : f >= 1e-5 ? "M" : f >= 1e-6 ? "C" : f >= 1e-7 ? "B" : "A");
const flareText = (f) => `${FLARE(f)}${(f / ({ X: 1e-4, M: 1e-5, C: 1e-6, B: 1e-7, A: 1e-8 }[FLARE(f)])).toFixed(1)}`;
const DAYS = { kp: 7, viento: 3, campo: 3, xray: 1 };
const TABS = [["kp", "Kp"], ["viento", "Viento solar"], ["campo", "Campo magnético"], ["xray", "Rayos X"]];

function get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }
function set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* sin almacenamiento */ } }

export default definePlugin({
  id: "swpc",
  webApi: 1,
  widgets: [{
    id: "kp",
    title: "Clima espacial · NOAA SWPC",
    category: "cielo",
    span: 6,
    order: 30,
    async render(el, ctx) {
      const { api, qs, esc, chart, timeAxis, valueAxis } = ctx;
      const tab = TABS.some(([id]) => id === get(KEY, "kp")) ? get(KEY, "kp") : "kp";
      const series = async (key, days) => {
        try { return (await api(`/series/${key}${qs({ from: new Date(Date.now() - days * 86400e3).toISOString() })}`)).data; } catch { return []; }
      };
      const last = (s) => (s.length ? s[s.length - 1] : null);
      // Valores actuales: siempre visibles, sea cual sea la pestaña
      const [kp, speed, bt, bz, xr] = await Promise.all([series("swpc.kp", DAYS.kp), series("swpc.solar_wind_speed", DAYS.viento),
        series("swpc.imf_bt", DAYS.campo), series("swpc.imf_bz", DAYS.campo), series("swpc.xray_flux_long", DAYS.xray)]);
      if (!kp.length && !speed.length && !xr.length) { el.innerHTML = `<div class="empty">Sin datos de clima espacial todavía.</div>`; return; }
      const k = last(kp), v = last(speed), z = last(bz), x = last(xr);
      const now = [
        k ? `Kp <b>${k.v.toFixed(1)}</b> (${esc(LEVEL(k.v))})` : "Kp: sin dato",
        v ? `viento <b>${(v.v / 1000).toFixed(0)} km/s</b>` : "viento: sin dato",
        z ? `Bz <b>${z.v.toFixed(1)} nT</b>${z.v <= -5 ? " (sur: favorece auroras)" : ""}` : "Bz: sin dato",
        x ? `rayos X <b>${flareText(x.v)}</b>` : "rayos X: sin dato"];
      el.innerHTML = `<div class="muted">${now.join(" · ")}</div>
        <div role="tablist" aria-label="Magnitud" class="row" style="gap:6px;flex-wrap:wrap;margin:8px 0">${TABS.map(([id, label]) =>
          `<button type="button" role="tab" data-t="${id}" aria-selected="${id === tab}" style="${id === tab ? "font-weight:600;box-shadow:inset 0 -2px 0 currentColor" : ""}">${esc(label)}</button>`).join("")}</div>
        <div class="chart"></div>
        <div class="attr">NOAA SWPC · Kp ≥ 5 = tormenta (posibles auroras y fallos de GNSS) · Bz negativo y sostenido favorece las tormentas ·
          clases de rayos X: A, B, C, M y X (las M y X pueden causar apagones de radio)</div>`;
      el.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => { set(KEY, b.dataset.t); this.render(el, ctx); }));
      const pts = (s, f = (x) => x) => s.map((p) => [p.t, f(p.v)]);
      const empty = (s) => { if (!s.length) { el.querySelector(".chart").outerHTML = `<div class="empty">Sin datos de esta magnitud en las últimas horas.</div>`; return true; } return false; };
      const base = { tooltip: { trigger: "axis" }, xAxis: timeAxis() };
      if (tab === "kp") {
        if (empty(kp)) return;
        chart(el.querySelector(".chart"), { ...base, yAxis: valueAxis("Kp", { min: 0, max: 9, scale: false }),
          series: [{ name: "Kp", type: "bar", barMaxWidth: 8, itemStyle: { opacity: 0.7 }, data: pts(kp) }] });
      } else if (tab === "viento") {
        if (empty(speed)) return;
        chart(el.querySelector(".chart"), { ...base, yAxis: valueAxis("km/s", { min: 0, scale: false }),
          series: [{ name: "Velocidad", type: "line", showSymbol: false, data: pts(speed, (m) => m / 1000) }] });
      } else if (tab === "campo") {
        if (empty([...bt, ...bz])) return;
        chart(el.querySelector(".chart"), { ...base, legend: { top: 0 }, yAxis: valueAxis("nT", { scale: true }),
          series: [{ name: "Bt (total)", type: "line", showSymbol: false, data: pts(bt) },
            { name: "Bz (norte–sur)", type: "line", showSymbol: false, data: pts(bz), markLine: { silent: true, symbol: "none", data: [{ yAxis: 0 }] } }] });
      } else {
        if (empty(xr)) return;
        chart(el.querySelector(".chart"), { ...base, yAxis: { ...valueAxis("clase", { scale: false }), type: "log", min: 1e-8, max: 1e-3,
          axisLabel: { formatter: (v) => ({ 1e-8: "A", 1e-7: "B", 1e-6: "C", 1e-5: "M", 1e-4: "X" })[v] ?? "" } },
          series: [{ name: "Rayos X 0,1–0,8 nm", type: "line", showSymbol: false, data: pts(xr.filter((p) => p.v > 0)),
            markLine: { silent: true, symbol: "none", label: { formatter: (p) => p.name }, data: [
              { yAxis: 1e-6, name: "C" }, { yAxis: 1e-5, name: "M" }, { yAxis: 1e-4, name: "X" }] } }] });
      }
    },
  }],
});

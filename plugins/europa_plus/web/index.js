// Parte web de Otea Plus (webApi 1): ciudades de Europa (y del Mundo, si se elige) con el tiempo y el aviso de su país.
import { definePlugin, helpers } from "/js/plugins.js";

const LVL = { yellow: "amarillo", orange: "naranja", red: "rojo" };
const COLOR = { red: "#ff453a", orange: "#ff9f0a", yellow: "#ffd60a", none: "#5ac8fa" };
const HAZARD = {
  wind: "viento", rain: "lluvia", "snow-ice": "nieve y hielo", "snow/ice": "nieve y hielo", thunderstorm: "tormentas",
  fog: "niebla", "high-temperature": "calor", "extreme-high-temperature": "calor extremo", "low-temperature": "frío",
  "extreme-low-temperature": "frío extremo", "coastal-event": "mar", "forest-fire": "incendios", avalanches: "aludes",
  flooding: "inundaciones", flood: "inundaciones", "rain-flood": "lluvia e inundaciones", otro: "otro",
};
// Los países vienen en inglés (Natural Earth): el navegador los nombra en español por su código ISO
const regions = (() => { try { return new Intl.DisplayNames(["es"], { type: "region" }); } catch { return null; } })();
const countryName = (iso2, fallback) => { try { return regions?.of(iso2) || fallback; } catch { return fallback; } };
// La temperatura va dibujada en el icono de cada ciudad: en 2D el shell no pinta etiquetas hasta el zoom 5, y a escala
// de Europa lo que importa es verla. Un icono por temperatura entera, unidad y nivel de aviso, hechos al pedirlos.
const BIG = 500000;      // desde aquí, la temperatura va en el icono
const LEVELS = ["none", "yellow", "orange", "red"];
function pill(text, level) {
  const c = document.createElement("canvas");
  c.width = 76; c.height = 38;
  const g = c.getContext("2d");
  g.fillStyle = COLOR[level]; g.strokeStyle = "#0b1a2a"; g.lineWidth = 3;
  g.beginPath(); g.roundRect(3, 3, 70, 32, 16); g.fill(); g.stroke();
  g.fillStyle = "#0b1a2a"; g.font = "700 20px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
  g.fillText(text, 38, 20);
  return c;
}
function dot(level) {
  const c = document.createElement("canvas");
  c.width = 28; c.height = 28;
  const g = c.getContext("2d");
  g.fillStyle = COLOR[level]; g.strokeStyle = "#0b1a2a"; g.lineWidth = 3;
  g.beginPath(); g.arc(14, 14, 9, 0, 2 * Math.PI); g.fill(); g.stroke();
  return c;
}
const icons = {};
for (const lv of LEVELS) icons[`ep:dot:${lv}`] = () => dot(lv);
for (const unit of ["c", "f"]) for (let t = -80; t <= 140; t++) for (const lv of LEVELS) icons[`ep:${unit}:${t}:${lv}`] = () => pill(`${t}°`, lv);
const iconFor = (c) => {
  const f = helpers.tempUnit() === "°F", t = Math.max(-80, Math.min(140, Math.round(f ? c.temp_c * 9 / 5 + 32 : c.temp_c)));
  return `ep:${f ? "f" : "c"}:${t}:${c.alert?.level || "none"}`;
};
// Defensa: una marca de dirección de texto invisible en un nombre rompe las etiquetas de Cesium (RangeError)
const plain = (t) => String(t ?? "").replace(/[​-‏‪-‮⁠-⁯﻿]/g, "").trim();
const hazardText = (h) => HAZARD[h] || String(h).replace(/-/g, " ");
const alertText = (a) => (a && a.level
  ? `Aviso ${LVL[a.level]} en el país: ${a.hazards.map((x) => hazardText(x.hazard)).join(", ")} (${a.areas} zona${a.areas === 1 ? "" : "s"})`
  : a ? "Sin avisos vigentes en el país" : "País sin feed de avisos (Meteoalarm)");

export default definePlugin({
  id: "europa_plus",
  webApi: 1,
  icons,
  widgets: [{
    id: "resumen",
    title: "Europa de un vistazo",
    category: "tiempo",
    span: 6,
    order: 12,
    pages: ["riesgos"],
    refreshMs: 600000,
    async render(el, { api, esc, fmtTemp, fmtWind, tempUnit, windUnit }) {
      const body = await api("/x/europa_plus/resumen");
      const d = body.data;
      if (!d.cities) { el.innerHTML = `<div class="empty">${esc(body.meta?.warnings?.[0] || "Aún sin datos.")}</div>`; return; }
      const list = (rows, fmt) => rows.map((r) => `<li>${esc(r.name)} <span class="muted">${esc(countryName(r.iso2, r.country))}</span> <b>${fmt(r)}</b></li>`).join("");
      const alerts = d.alerts.length
        ? `<ul class="list">${d.alerts.map((a) => `<li><span class="dot ${a.level}"></span> <b>${esc(countryName(a.iso2, a.country))}</b> · ${LVL[a.level]}
            <span class="muted">${esc(a.hazards.map((h) => hazardText(h.hazard)).join(", "))}</span></li>`).join("")}</ul>`
        : `<div class="muted"><span class="dot green"></span> Ningún país europeo con avisos amarillos o más ahora.</div>`;
      const scope = d.alcance === "mundo" ? "Europa y el Mundo" : "Europa";
      el.innerHTML = `<h4>Países con aviso</h4>${alerts}
        <div class="grid3">
          <div><h4>Más calor</h4><ul class="list">${list(d.hottest, (r) => `${fmtTemp(r.temp_c)}${tempUnit()}`)}</ul></div>
          <div><h4>Más frío</h4><ul class="list">${list(d.coldest, (r) => `${fmtTemp(r.temp_c)}${tempUnit()}`)}</ul></div>
          <div><h4>Más viento (rachas)</h4><ul class="list">${list(d.windiest, (r) => `${fmtWind(r.gust_ms)} ${windUnit()}`)}</ul></div>
        </div>
        <div class="attr">${esc(scope)}: ${d.cities} ciudades de ${d.countries} países. Información limitada: tiempo ahora y 3 días; el aviso es el del país entero (Meteoalarm, sin zonas).</div>`;
    },
  }],
  overlays: [{
    id: "ciudades",
    label: "Europa: temperatura y avisos por ciudad",
    defaultOn: false,
    refreshMs: 600000,
    attribution: "Open-Meteo · MeteoAlarm · Natural Earth",
    load: async (ctx) => (await ctx.api("/x/europa_plus/ciudades")).data,
    // Con `id` las marcas no se agrupan en burbujas. Las capitales y las ciudades de 500 000 o más llevan la temperatura
    // en el icono (se lee a escala de Europa); los núcleos menores son un punto con su nombre y temperatura al acercarse,
    // para que 400 marcas no se pisen.
    mark: (c) => {
      const big = c.capital || c.pop >= BIG;
      return {
        id: `europa_plus:${c.id}`, lon: c.lon, lat: c.lat, alt_m: 0, color: COLOR[c.alert?.level || "none"],
        size: c.capital ? 9 : big ? 8 : 6,
        icon: big && c.temp_c != null ? iconFor(c) : `ep:dot:${c.alert?.level || "none"}`,
        scale: c.capital ? 0.85 : big ? 0.65 : 0.5,
        label: big || c.temp_c == null ? plain(c.name) : `${plain(c.name)} ${helpers.fmtTemp(c.temp_c)}°`,
        labelMaxDistance: c.capital ? 3e6 : big ? 1e6 : 2e5,
      };
    },
    pick: (c, ctx) => {
      const { esc, fmtTemp, fmtWind, tempUnit, windUnit, fmtTime, WMO } = ctx;
      const days = c.days.map((x) => `<dt>${esc(fmtTime(`${x.date}T12:00:00Z`, "UTC", { weekday: "short", day: "numeric" }))}</dt>
        <dd>${fmtTemp(x.tmin_c)}–${fmtTemp(x.tmax_c)}${tempUnit()}${x.precip_mm ? ` · ${x.precip_mm} mm` : ""} · ${esc(WMO?.[x.code] || "")}</dd>`).join("");
      ctx.ui.show(`<b>${esc(c.name)}</b> <span class="muted">${esc(countryName(c.iso2, c.country))}${c.capital ? " · capital" : ""}</span>
        <dl class="kv"><dt>Ahora</dt><dd>${fmtTemp(c.temp_c)}${tempUnit()} · ${esc(WMO?.[c.code] || "")}</dd>
        <dt>Viento</dt><dd>${fmtWind(c.wind_ms)} ${windUnit()} (rachas ${fmtWind(c.gust_ms)})</dd>${days}</dl>
        <p class="muted"><span class="dot ${c.alert?.level || "green"}"></span> ${esc(alertText(c.alert))}</p>`);
    },
    status: (items) => `${items.length} ciudades`,
  }],
});

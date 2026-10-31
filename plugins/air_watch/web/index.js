// Parte web de air-watch (webApi 1): seguridad aérea, vuelos bajos frente a la lluvia y capa del mapa.
import { definePlugin } from "/js/plugins.js";

const ROLE_COLOR = { "pasadas paralelas": "#ff9f0a", "agrícola o extinción": "#30d158", "helicóptero": "#64d2ff",
  "vuelo bajo": "#bf5af2", militar: "#ff453a" };
const REGION = { "es-peninsula": "Península y Baleares", "es-canarias": "Canarias" };

export default definePlugin({
  id: "air-watch",
  webApi: 1,
  widgets: [{
    id: "security",
    title: "Seguridad aérea",
    category: "trafico",
    span: 6,
    order: 12,
    pages: ["riesgos", "panel"],
    async render(el, { api, esc, fmtTime }) {
      const d = (await api("/x/air-watch/status")).data;
      if (!d.updated_at) {
        el.innerHTML = `<div class="empty">Esperando la primera pasada de aviones${d.quota_blocked_until
          ? ` (cupo de adsb.lol agotado hasta ${esc(fmtTime(d.quota_blocked_until))})` : ""}.</div>`;
        return;
      }
      const line = (ok, text) => `<li><span class="${ok ? "ok" : "warn"}" aria-hidden="true">●</span> ${text}</li>`;
      const mil = Object.entries(d.military || {}).map(([r, m]) => line(!m.surge,
        `Militares en vuelo · ${esc(REGION[r] || r)}: <b>${m.count}</b>${m.median != null ? ` <span class="muted">(normal a esta hora: ${Math.round(m.median)})</span>`
          : ` <span class="muted">(aún sin base: ${m.samples} muestras)</span>`}`)).join("");
      el.innerHTML = `<ul class="list">
        ${line(!d.emergencies.length, d.emergencies.length ? `<b>${d.emergencies.length} en emergencia:</b> ${d.emergencies.map((e) =>
          `${esc(e.label)} (${esc(e.reason)})`).join(", ")}` : "Ningún avión con código de emergencia")}
        ${line(!d.gnss.length, d.gnss.length ? `<b>Posible interferencia GPS</b> en ${d.gnss.length} zona(s): ${d.gnss.map((c) =>
          `${c.lat.toFixed(1)}, ${c.lon.toFixed(1)} (${c.degraded}/${c.total})`).join(" · ")}` : "Sin señales de interferencia GPS")}
        ${line(true, d.loitering.length ? `${d.loitering.length} avión(es) dando vueltas: ${d.loitering.map((l) =>
          `${esc(l.label)} ${l.minutes} min`).join(", ")}` : "Ningún avión dando vueltas")}
        ${mil}</ul>
        <div class="attr">${d.aircraft} aviones · pasada ${esc(fmtTime(d.updated_at))}${d.sampling_s ? ` · cada ${Math.round(d.sampling_s / 60)} min (cupo de adsb.lol)` : ""}.
          Cálculo propio con datos ADS-B: no es un aviso oficial.</div>`;
    },
  }, {
    id: "low-flights",
    title: "Vuelos bajos y trabajo aéreo · frente a la lluvia",
    category: "trafico",
    span: 12,
    order: 13,
    pages: ["riesgos"],
    async render(el, { api, qs, esc, fmtTime, chart, timeAxis, valueAxis, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      const d = (await api(`/x/air-watch/flights${qs({ location_id: location.id, days: 60 })}`)).data;
      const roles = [...new Set(d.days.flatMap((x) => Object.keys(x.flights)))];
      el.innerHTML = `<div class="muted">Hasta ${d.radius_km} km de ${esc(location.name)} · últimos 60 días</div>
        <div class="chart"></div>
        ${d.flights.length ? `<div class="scroll"><table><thead><tr><th>Cuándo</th><th>Avión</th><th>Tipo de vuelo</th>
          <th>Altura</th><th>Por qué</th></tr></thead><tbody>${d.flights.slice(0, 80).map((f) => { const p = f.properties || {};
          return `<tr><td>${esc(fmtTime(f.updated_at || f.started_at))}</td><td>${esc(p.registration || p.callsign || p.hex)}
            <span class="muted">${esc(p.type || "")}</span></td><td><span style="color:${ROLE_COLOR[p.role] || "#999"}">●</span> ${esc(p.role)}</td>
            <td>${p.agl_m != null ? `~${Math.max(0, p.agl_m)} m` : "–"}</td><td class="muted">${esc((p.reasons || []).join(" · "))}</td></tr>`; }).join("")}
          </tbody></table></div>` : `<div class="empty">Aún no se ha visto ningún vuelo bajo cerca.</div>`}
        <div class="attr">${esc(d.note)} Las estelas de los aviones comerciales son vapor de agua condensado a 10–12 km.</div>`;
      chart(el.querySelector(".chart"), {
        tooltip: { trigger: "axis" }, legend: { top: 0 },
        xAxis: timeAxis(), yAxis: [valueAxis("vuelos", { min: 0, minInterval: 1, scale: false }),
          valueAxis("mm", { position: "right", min: 0, splitLine: { show: false } })],
        series: [
          ...roles.map((r) => ({ name: r, type: "bar", stack: "v", barMaxWidth: 10, itemStyle: { color: ROLE_COLOR[r] },
            data: d.days.map((x) => [x.date, x.flights[r] || 0]) })),
          { name: "Lluvia (mm)", type: "line", yAxisIndex: 1, showSymbol: false, step: "middle",
            lineStyle: { color: "#0a84ff" }, data: d.rain.map((x) => [x.date, x.mm]) },
        ],
      });
    },
  }],
  overlays: [{
    id: "security", label: "Seguridad aérea (emergencias, interferencia GPS, vueltas)", defaultOn: false,
    refreshMs: 5 * 60000, attribution: "adsb.lol (ODbL)",
    load: async ({ api }) => {
      const d = (await api("/x/air-watch/status")).data;
      return [...d.emergencies.map((e) => ({ kind: "emg", ...e })), ...d.gnss.map((c) => ({ kind: "gnss", ...c })),
        ...d.loitering.map((l) => ({ kind: "loit", ...l }))];
    },
    mark: (x) => ({ lon: x.lon, lat: x.lat, size: x.kind === "emg" ? 12 : 8,
      color: x.kind === "emg" ? "#ff2d55" : x.kind === "gnss" ? "#ffd60a" : "#64d2ff",
      label: x.kind === "emg" ? `${x.label} ${x.code || ""}` : x.kind === "loit" ? x.label : null }),
    shapes: (list) => list.filter((x) => x.kind === "gnss").map((c) => { const h = c.size_deg / 2;
      return { type: "polygon", color: "#ffd60a", fill: 0.25, width: 1,
        coords: [[c.lon - h, c.lat - h], [c.lon + h, c.lat - h], [c.lon + h, c.lat + h], [c.lon - h, c.lat + h]] }; }),
    pick: (x, { ui, esc }) => ui.show(x.kind === "emg" ? `<b>${esc(x.label)}</b><div>${esc(x.reason)}</div>
        <div class="muted">${esc(x.type || "")} · ${x.alt_m != null ? Math.round(x.alt_m) + " m" : ""}</div>`
      : x.kind === "gnss" ? `<b>Posible interferencia GPS</b><div>${x.degraded} de ${x.total} aviones con la posición degradada
        (NACp &lt; 8) en esta celda de 1°.</div><small>Método GPSJam: indica interferencia, no la confirma.</small>`
        : `<b>${esc(x.label)}</b><div>${x.minutes} min en un radio de ${x.radius_km} km</div><div class="muted">${esc(x.type || "")}</div>`),
    status: (list) => (list.length ? `${list.length} alertas aéreas` : null),
  }],
});

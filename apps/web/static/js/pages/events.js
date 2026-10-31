import { api, esc, fmtTime, qs, typeLabel } from "../api.js";
import { chart, timeAxis, valueAxis } from "../charts.js";

// Regiones fijas; delante va «Alrededor de mis ubicaciones», que sale de las ubicaciones de la instancia
const FIXED_REGIONS = {
  "España y entorno": "-19.5,26.5,6,45",
  "Europa y Mediterráneo": "-30,25,40,72",
  "Mundo": "",
};
let REGIONS = FIXED_REGIONS;
const MARGIN_DEG = 6;

/** bbox (oeste,sur,este,norte) que abarca todas las ubicaciones con un margen; null si no hay ninguna. */
export function locationsBbox(locations, margin = MARGIN_DEG) {
  if (!locations.length) return null;
  const lats = locations.map((l) => l.lat), lons = locations.map((l) => l.lon);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  return [clamp(Math.min(...lons) - margin, -180, 180), clamp(Math.min(...lats) - margin, -90, 90),
          clamp(Math.max(...lons) + margin, -180, 180), clamp(Math.max(...lats) + margin, -90, 90)]
    .map((v) => v.toFixed(2)).join(",");
}
const LEVEL = { red: "rojo", orange: "naranja", yellow: "amarillo", green: "verde" };
const SEV_RANK = { extreme: 4, severe: 3, moderate: 2, minor: 1, unknown: 0 };
const TYPES = ["earthquake", "fire", "tropical_cyclone", "storm", "flood", "volcano", "drought", "dust", "ice", "other"];

export async function renderEvents(view, app) {
  const mine = locationsBbox(app?.locations || []);
  REGIONS = mine ? { "Alrededor de mis ubicaciones": mine, ...FIXED_REGIONS } : FIXED_REGIONS;
  view.innerHTML = `
  <div class="grid">
    <div class="card">
      <h2>Eventos y catástrofes en España y el mundo</h2>
      <div class="row">
        <select id="evRegion">${Object.keys(REGIONS).map((r) => `<option>${r}</option>`).join("")}</select>
        <select id="evDays"><option value="7">7 días</option><option value="30" selected>30 días</option>
          <option value="365">1 año</option><option value="3650">10 años</option></select>
        <select id="evType"><option value="">Todos los tipos</option>${TYPES.map((t) => `<option value="${t}">${typeLabel(t)}</option>`).join("")}</select>
        <label>Magnitud mín. <input id="evMag" type="number" step="0.5" style="width:70px"></label>
      </div>
      <div class="chart" id="evChart"></div>
    </div>
    <div class="card"><h2>Lista <span class="right muted" id="evCount"></span></h2><div id="evTable" class="scroll"></div></div>
    <div class="card"><h2>Avisos oficiales vigentes (moderados o más) <span class="right muted" id="evAlertCount"></span></h2>
      <div id="evAlerts" class="scroll"><div class="skeleton"><i></i><i></i></div></div></div>
  </div>`;
  officialAlerts();
  const draw = () => load().catch((e) => (document.getElementById("evTable").textContent = e.message));
  ["evRegion", "evDays", "evType", "evMag"].forEach((id) => document.getElementById(id).addEventListener("change", draw));
  await draw();
}

function officialAlerts() {
  const $ = (id) => document.getElementById(id);
  api(`/alerts${qs({ min_severity: "moderate" })}`).then(({ data }) => {
    const list = [...data.alerts].sort((a, b) => (SEV_RANK[b.severity] || 0) - (SEV_RANK[a.severity] || 0));
    $("evAlertCount").textContent = `${list.length}`;
    $("evAlerts").innerHTML = list.length ? `<ul class="list">${list.slice(0, 80).map((a) => `<li>
        <span class="dot ${esc(a.level || "")}" aria-hidden="true"></span> <b>${esc(a.headline || a.event)}</b>
        <span class="muted">${esc(LEVEL[a.level] || a.severity)} · ${esc(fmtTime(a.onset || a.sent))} → ${esc(fmtTime(a.expires))}
          · ${esc(a.sender || a.source)}</span>${a.properties?.derived ? ` <span class="pill">cálculo propio</span>` : ""}</li>`).join("")}</ul>`
      : `<div class="empty">Sin avisos moderados o más graves vigentes.</div>`;
  }).catch((e) => { $("evAlerts").innerHTML = `<div class="empty err">Avisos no disponibles: ${esc(e.message)}</div>`; });
}

async function load() {
  const bbox = REGIONS[document.getElementById("evRegion").value];
  const days = +document.getElementById("evDays").value;
  const types = document.getElementById("evType").value;
  const mag = document.getElementById("evMag").value;
  const from = new Date(Date.now() - days * 86400e3).toISOString();
  const [timeline, fc] = await Promise.all([
    api(`/events/timeline${qs({ bucket: days > 400 ? "month" : "day", types, bbox, from })}`),
    api(`/events${qs({ types, bbox, from, min_magnitude: mag, limit: 1500 })}`),
  ]);
  const byType = {};
  for (const r of timeline.data) (byType[r.type] ||= []).push([r.t, r.n]);
  chart(document.getElementById("evChart"), {
    xAxis: timeAxis(), yAxis: valueAxis("eventos", { scale: false, min: 0, minInterval: 1 }),
    series: Object.entries(byType).map(([t, data]) => ({ name: typeLabel(t), type: "bar", stack: "n", data, barMaxWidth: 14 })),
  });
  const feats = fc.features;
  document.getElementById("evCount").textContent = `${feats.length} eventos`;
  document.getElementById("evTable").innerHTML = feats.length ? `<table><thead><tr><th>Fecha (local)</th><th>Tipo</th>
    <th>Título</th><th>Mag.</th><th>Fuente</th><th></th></tr></thead><tbody>${feats.map((f) => {
      const p = f.properties, c = f.geometry?.type === "Point" ? f.geometry.coordinates : null;
      return `<tr><td>${fmtTime(p.started_at, undefined, { dateStyle: "short", timeStyle: "short" })}</td>
        <td><span class="pill">${esc(typeLabel(p.type))}</span></td><td>${esc(p.title || p.external_id)}
        ${p.properties?.alert ? `<span class="pill">${esc(p.properties.alert)}</span>` : ""}</td>
        <td>${p.magnitude != null ? `${p.magnitude} ${esc(p.magnitude_unit || "")}` : ""}</td><td>${esc(p.source)}</td>
        <td>${c ? `<a href="mapa.html#${c[1]},${c[0]},7">mapa</a>` : ""} ${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">ficha</a>` : ""}</td></tr>`;
    }).join("")}</tbody></table>` : `<div class="empty">Sin eventos con esos filtros.</div>`;
}

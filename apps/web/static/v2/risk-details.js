// Adaptador V2: eventos y avisos; los widgets de agua, tráfico y cielo tienen su propia sección.
// Página Riesgos: lo que pasa alrededor de la ubicación elegida. Eventos cercanos (terremotos, ciclones,
// incendios, volcanes, GDACS, Copernicus EMS…) en un diagrama polar SVG que funciona sin Internet, avisos
// vigentes y las tarjetas de los plugins (pages: ["riesgos"]).
import { api, esc, fmtTime, qs, store, typeLabel } from "../js/api.js";
import { card as nearCard } from "../js/nearby.js";
import { renderWidgets, widgetsOfTopic } from "../js/plugins.js";

const RADII = [100, 300, 1000, 3000];
const WINDOWS = { 1: "24 h", 7: "7 días", 30: "30 días", 365: "1 año" };
const COLOR = { earthquake: "#ff8c42", fire: "#ff3b30", tropical_cyclone: "#bf5af2", storm: "#bf5af2", volcano: "#ff2d55",
  flood: "#0a84ff", drought: "#d4a017", dust: "#c8a165", disaster: "#8e8e93", other: "#8e8e93",
  aircraft_emergency: "#ff2d55", gnss_interference: "#ffd60a", aircraft_loitering: "#64d2ff", low_flight: "#30d158",
  road_incident: "#ff9f0a" };

function bearing(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, y = Math.sin((lon2 - lon1) * r) * Math.cos(lat2 * r);
  const x = Math.cos(lat1 * r) * Math.sin(lat2 * r) - Math.sin(lat1 * r) * Math.cos(lat2 * r) * Math.cos((lon2 - lon1) * r);
  return (Math.atan2(y, x) / r + 360) % 360;
}
// Gravedad comparable entre fuentes: magnitud sísmica, viento de ciclón (m/s) o, si no hay, el nivel GDACS
function gravity(e) {
  const p = e.properties || {};
  if (e.type === "earthquake" && e.magnitude != null) return e.magnitude;
  if (e.type === "tropical_cyclone" && e.magnitude != null) return e.magnitude / 8;
  return { Red: 6, Orange: 4.5, Green: 3 }[p.alertlevel || p.alert_level] ?? 3;
}

function polar(events, loc, radius) {
  const size = 320, c = size / 2, R = c - 18;
  const scale = (d) => (Math.sqrt(Math.min(d, radius) / radius)) * R;     // raíz: lo cercano gana espacio
  const rings = [0.1, 0.3, 1].map((f) => radius * f).filter((d, i, a) => a.indexOf(d) === i);
  const dots = events.map((e) => {
    const b = bearing(loc.lat, loc.lon, e.lat, e.lon) * Math.PI / 180, r = scale(e.distance_km);
    const x = c + r * Math.sin(b), y = c - r * Math.cos(b), g = gravity(e);
    return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${Math.max(3, Math.min(11, g * 1.4)).toFixed(1)}"
      fill="${COLOR[e.type] || COLOR.other}" fill-opacity=".75" stroke="var(--panel)"><title>${esc(e.title || typeLabel(e.type))}
${Math.round(e.distance_km)} km · ${esc(fmtTime(e.started_at))}</title></circle>`;
  }).join("");
  return `<svg viewBox="0 0 ${size} ${size}" role="img" aria-label="Eventos alrededor de ${esc(loc.name)} hasta ${radius} km"
      style="width:100%;max-width:${size}px;display:block;margin:auto">
    ${rings.map((d) => `<circle cx="${c}" cy="${c}" r="${scale(d).toFixed(1)}" fill="none" stroke="var(--line)"/>
      <text x="${c + 3}" y="${(c - scale(d) + 11).toFixed(1)}" font-size="10" fill="var(--muted)">${d} km</text>`).join("")}
    ${["N", "E", "S", "O"].map((t, i) => { const a = i * Math.PI / 2;
      return `<text x="${(c + (R + 10) * Math.sin(a)).toFixed(1)}" y="${(c - (R + 10) * Math.cos(a) + 4).toFixed(1)}" font-size="11"
        text-anchor="middle" fill="var(--muted)">${t}</text>`; }).join("")}
    ${dots}<circle cx="${c}" cy="${c}" r="4" fill="var(--accent)"><title>${esc(loc.name)}</title></circle></svg>`;
}

export async function renderRisks(view, app) {
  const loc = app.location;
  if (!loc) { view.innerHTML = `<div class="empty">Añade una ubicación con el buscador para ver los riesgos a su alrededor.</div>`; return; }
  const pref = store.get("dt.risks", { radius: Math.min(3000, Math.max(100, loc.watch_radius_km || 300)), days: 7, types: [] });
  view.innerHTML = `
  <div class="grid">
    <div class="card"><h2>Avisos y alertas cerca de ${esc(loc.name)} <span class="right muted" id="rkAlertCount"></span></h2>
      <div id="rkAlerts" class="near-grid"><div class="skeleton"><i></i><i></i></div></div></div>
    <div class="card span-5"><h2>Alrededor de ${esc(loc.name)}</h2>
      <div class="row" role="group" aria-label="Filtros">
        <label>Radio <select id="rkRadius">${RADII.map((r) => `<option value="${r}" ${r === pref.radius ? "selected" : ""}>${r} km</option>`).join("")}</select></label>
        <label>Ventana <select id="rkDays">${Object.entries(WINDOWS).map(([d, t]) => `<option value="${d}" ${+d === pref.days ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      </div>
      <div id="rkTypes" class="row" style="margin:8px 0" role="group" aria-label="Tipos de evento"></div>
      <div id="rkPolar"><div class="empty">Cargando…</div></div>
      <div class="attr">Distancia en escala de raíz cuadrada. Tamaño: magnitud o intensidad.
        <a id="rkMap" href="mapa.html">Ver en el mapa ↗</a></div>
    </div>
    <div class="card span-7"><h2>Eventos cercanos <span class="right muted" id="rkCount"></span></h2>
      <div class="row" style="margin-bottom:6px"><label>Ordenar por <select id="rkSort"><option value="near">cercanía</option>
        <option value="grav">gravedad</option><option value="new">más recientes</option></select></label></div>
      <div id="rkList" class="scroll" aria-live="polite"><div class="empty">Cargando…</div></div></div>
    <div id="rkWidgets" style="display:contents"></div>
  </div>`;
  const $ = (id) => view.querySelector("#" + id);
  $("rkMap").href = `mapa.html#${loc.lat.toFixed(4)},${loc.lon.toFixed(4)},6;v=2d;o=locations,quakes,events,meteoalarm.zones,nhc.storms`;
  let rows = [];
  const draw = () => {
    const on = new Set(pref.types);
    const list = rows.filter((e) => !on.size || on.has(e.type));
    const sorted = [...list].sort({ near: (a, b) => a.distance_km - b.distance_km, grav: (a, b) => gravity(b) - gravity(a),
      new: (a, b) => (b.started_at > a.started_at ? 1 : -1) }[$("rkSort").value]);
    $("rkPolar").innerHTML = polar(list.filter((e) => e.lat != null), loc, pref.radius);
    $("rkCount").textContent = `${list.length} en ${pref.radius} km · ${WINDOWS[pref.days]}`;
    $("rkList").innerHTML = sorted.length ? `<table><thead><tr><th>Tipo</th><th>Qué</th><th>Distancia</th><th>Cuándo</th><th>Fuente</th></tr></thead>
      <tbody>${sorted.slice(0, 300).map((e) => `<tr><td><span style="color:${COLOR[e.type] || COLOR.other}" aria-hidden="true">●</span> ${esc(typeLabel(e.type))}</td>
        <td>${e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title || "–")}</a>` : esc(e.title || "–")}</td>
        <td>${Math.round(e.distance_km)} km</td><td>${esc(fmtTime(e.started_at))}</td><td class="muted">${esc(e.source)}</td></tr>`).join("")}</tbody></table>`
      : `<div class="empty">Nada en ${pref.radius} km en ${WINDOWS[pref.days]}. Prueba con un radio o una ventana mayores.</div>`;
  };
  const renderTypes = () => {
    const present = [...new Set(rows.map((e) => e.type))].sort();
    $("rkTypes").innerHTML = present.map((t) => `<label class="pill"><input type="checkbox" data-t="${esc(t)}"
      ${pref.types.includes(t) ? "checked" : ""}> ${esc(typeLabel(t))}</label>`).join("") || `<span class="muted">Sin eventos</span>`;
    $("rkTypes").querySelectorAll("[data-t]").forEach((el) => el.addEventListener("change", () => {
      pref.types = [...$("rkTypes").querySelectorAll("[data-t]:checked")].map((x) => x.dataset.t);
      store.set("dt.risks", pref); draw();
    }));
  };
  const load = async () => {
    $("rkList").innerHTML = `<div class="empty">Cargando…</div>`;
    try {
      rows = (await api(`/events/near${qs({ location_id: loc.id, radius_km: pref.radius, days: pref.days })}`)).data;
      pref.types = pref.types.filter((t) => rows.some((e) => e.type === t));
      renderTypes(); draw();
    } catch (e) { $("rkList").innerHTML = `<div class="empty err">No se pudieron cargar los eventos: ${esc(e.message)}</div>`; }
  };
  $("rkRadius").addEventListener("change", (e) => { pref.radius = +e.target.value; store.set("dt.risks", pref); load(); });
  $("rkDays").addEventListener("change", (e) => { pref.days = +e.target.value; store.set("dt.risks", pref); load(); });
  $("rkSort").addEventListener("change", draw);

  // Avisos y alertas de esta ubicación: lo mismo que «Lo importante cerca» del Panel, sin límite
  const alerts = api(`/nearby${qs({ location_id: loc.id, min_level: "yellow", limit: 100 })}`).then(({ data }) => {
    $("rkAlertCount").textContent = data.items.length ? `${data.items.length}` : "";
    $("rkAlerts").innerHTML = data.items.length ? data.items.map((it) => nearCard(it)).join("")
      : `<div class="empty" style="grid-column:1/-1">Sin avisos ni alertas cerca de ${esc(loc.name)}.
          Los avisos de toda España están en <a href="#riesgos/mundo">España y mundo</a>.</div>`;
  }).catch((e) => { $("rkAlerts").innerHTML = `<div class="empty err">Avisos no disponibles: ${esc(e.message)}</div>`; });
  await Promise.all([load(), alerts, renderWidgets($("rkWidgets"), "tema-riesgos", { location: loc, app }, widgetsOfTopic)]);
}

// Vista Alertas: los avisos oficiales vigentes (por zona y gravedad) y los eventos recientes (sismos, incendios, ciclones,
// inundaciones, carreteras) sobre un mapa 2D ligero. Lo mismo que Transporte: cifras y listas a un lado, mapa al otro.
import { api, esc, qs, store, toast } from "./api.js";

const $ = (id) => document.getElementById(id);
const LEVEL = { red: ["Rojo", "#ff453a", 3], orange: ["Naranja", "#ff9f0a", 2], yellow: ["Amarillo", "#ffd60a", 1] };
const TYPE = {
  earthquake: ["Terremoto", "#ff8c42", "sismo"], fire: ["Incendio", "#ff3b30", "fuego"], tropical_cyclone: ["Ciclón", "#bf5af2", "agua"],
  storm: ["Tormenta", "#bf5af2", "agua"], volcano: ["Volcán", "#ff2d55", "fuego"], flood: ["Inundación", "#0a84ff", "agua"],
  drought: ["Sequía", "#d4a017", "otros"], dust: ["Polvo", "#c8a165", "otros"], road_incident: ["Carretera", "#ff9f0a", "carretera"],
  other: ["Otro", "#aaaaaa", "otros"],
};
const BASES = {
  sat: { image: "base.esri", labels: "base.esri_labels", max: 19, paint: { "raster-brightness-max": 0.88, "raster-saturation": -0.08 } },
  plano: { image: "base.esri_light", labels: "base.esri_light_labels", max: 16, paint: {} },
};
const S = { alerts: [], events: [], zones: null, tab: "avisos", win: Number(store.get("dt.alertas.win", 7)) || 7, base: "sat", layers: {},
  levels: { red: true, orange: true, yellow: true }, groups: { sismo: true, fuego: true, agua: true, carretera: true, otros: true }, selected: null };
let map;

const typeOf = (e) => TYPE[e.type] || TYPE.other;
const ago = (iso) => {
  const m = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60000));
  return m < 60 ? `hace ${m} min` : m < 2880 ? `hace ${Math.round(m / 60)} h` : `hace ${Math.round(m / 1440)} días`;
};
const when = (iso) => (iso ? new Date(iso).toLocaleString("es-ES", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "–");

// ------------------------------------------------------------------ datos derivados
const activeAlerts = () => S.alerts.filter((a) => LEVEL[a.level]);
const shownAlerts = () => activeAlerts().filter((a) => S.levels[a.level]);
function windowEvents() {
  const since = Date.now() - S.win * 86400e3;
  return S.events.filter((e) => Date.parse(e.started_at) >= since && S.groups[typeOf(e)[2]]);
}
const quakes = (list) => list.filter((e) => e.type === "earthquake" && (e.magnitude ?? 0) >= 4);
/** El nivel más alto de cada zona EMMA, para pintarla. */
function zoneLevels() {
  const by = {};
  for (const a of shownAlerts()) for (const ar of a.areas || []) {
    const code = ar.geocodes?.EMMA_ID;
    if (code && (!by[code] || LEVEL[a.level][2] > LEVEL[by[code]][2])) by[code] = a.level;
  }
  return by;
}

// ------------------------------------------------------------------ mapa
function buildStyle() {
  const sources = {}, layers = [];
  for (const [key, b] of Object.entries(BASES)) {
    for (const [role, id] of [["img", b.image], ["lbl", b.labels]]) {
      sources[`${key}-${role}`] = { type: "raster", tiles: [`/v1/tiles/${id}/{z}/{x}/{y}`], tileSize: 256, maxzoom: S.layers[id]?.max_zoom ?? b.max };
      layers.push({ id: `${key}-${role}`, type: "raster", source: `${key}-${role}`, layout: { visibility: key === S.base ? "visible" : "none" },
        paint: { "raster-fade-duration": 0, ...(role === "img" ? b.paint : {}) } });
    }
  }
  return { version: 8, sources, layers };
}
function setBase(key) {
  S.base = key;
  store.set("dt.alertas.base", key);
  for (const k of Object.keys(BASES)) for (const role of ["img", "lbl"]) map.setLayoutProperty(`${k}-${role}`, "visibility", k === key ? "visible" : "none");
  document.querySelectorAll("#base button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.b === key)));
  const used = BASES[key];
  $("attrib").dataset.base = [S.layers[used.image]?.attribution, S.layers[used.labels]?.attribution].filter(Boolean).join(" · ");
  renderAttrib();
}
function renderAttrib() {
  const el = $("attrib");
  el.textContent = [el.dataset.data, el.dataset.base].filter(Boolean).join(" · ");
}

function zonesGeo() {
  if (!S.zones) return { type: "FeatureCollection", features: [] };
  const lv = zoneLevels();
  return { type: "FeatureCollection", features: S.zones.features.filter((f) => lv[f.properties.code]).map((f) => ({ ...f, properties: { ...f.properties, lv: lv[f.properties.code] } })) };
}
function eventsGeo() {
  return { type: "FeatureCollection", features: windowEvents().filter((e) => e.lon != null).map((e) => ({ type: "Feature", geometry: { type: "Point", coordinates: [e.lon, e.lat] },
    properties: { id: e.id, c: typeOf(e)[1], r: e.type === "earthquake" ? Math.max(4, 2 + (e.magnitude ?? 1) * 2.2) : 5.5 } })) };
}
function draw() {
  map.getSource("zones")?.setData(zonesGeo());
  map.getSource("events")?.setData(eventsGeo());
}
function initLayers() {
  map.addSource("zones", { type: "geojson", data: zonesGeo() });
  const color = ["match", ["get", "lv"], "red", "#ff453a", "orange", "#ff9f0a", "#ffd60a"];
  map.addLayer({ id: "zones-fill", type: "fill", source: "zones", paint: { "fill-color": color, "fill-opacity": ["match", ["get", "lv"], "red", 0.5, "orange", 0.42, 0.32] } });
  map.addLayer({ id: "zones-line", type: "line", source: "zones", paint: { "line-color": color, "line-width": 1.4 } });
  map.addSource("events", { type: "geojson", data: eventsGeo() });
  map.addLayer({ id: "events", type: "circle", source: "events", paint: { "circle-color": ["get", "c"], "circle-radius": ["get", "r"], "circle-opacity": 0.85,
    "circle-stroke-color": "#06100d", "circle-stroke-width": 1.2 } });
  map.addLayer({ id: "event-sel", type: "circle", source: "events", filter: ["==", ["get", "id"], ""],
    paint: { "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#fff", "circle-stroke-width": 2.5, "circle-radius": ["+", ["get", "r"], 5] } });
  map.on("click", "events", (e) => { const id = e.features[0]?.properties.id; if (id) pickEvent(id, false); });
  map.on("click", "zones-fill", (e) => {
    if (map.queryRenderedFeatures(e.point, { layers: ["events"] }).length) return;
    const code = e.features[0]?.properties.code;
    if (code) showZone(code);
  });
  for (const l of ["events", "zones-fill"]) {
    map.on("mouseenter", l, () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", l, () => { map.getCanvas().style.cursor = ""; });
  }
  map.on("click", (e) => { if (!map.queryRenderedFeatures(e.point, { layers: ["events", "zones-fill"] }).length) closeCard(); });
}

// ------------------------------------------------------------------ fichas
function openCard(html) {
  $("card").hidden = false;
  $("card").innerHTML = `<button class="x" aria-label="Cerrar">×</button>${html}`;
  $("card").querySelector(".x").onclick = closeCard;
}
function closeCard() {
  S.selected = null;
  $("card").hidden = true;
  map?.setFilter("event-sel", ["==", ["get", "id"], ""]);
}
function pickEvent(id, fly) {
  const e = S.events.find((x) => x.id === id);
  if (!e) return;
  S.selected = id;
  map.setFilter("event-sel", ["==", ["get", "id"], id]);
  if (fly && e.lon != null) map.flyTo({ center: [e.lon, e.lat], zoom: Math.max(map.getZoom(), 7), speed: 1.4 });
  const [name, color] = typeOf(e);
  openCard(`<h2><span class="al-chip" style="--c:${color}">${esc(name)}</span> ${e.magnitude != null ? `M ${e.magnitude}` : ""}</h2>
    <p>${esc(e.title || e.external_id || "")}</p>
    <dl><dt>Cuándo</dt><dd>${when(e.started_at)} (${ago(e.started_at)})</dd>${e.depth_km != null ? `<dt>Profundidad</dt><dd>${e.depth_km} km</dd>` : ""}
    <dt>Fuente</dt><dd>${esc(e.source)}</dd></dl>${e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener">Ficha oficial</a>` : ""}`);
}
function showZone(code, fit) {
  const f = S.zones?.features.find((x) => x.properties.code === code);
  const list = shownAlerts().filter((a) => (a.areas || []).some((ar) => ar.geocodes?.EMMA_ID === code));
  if (!f || !list.length) return;
  if (fit) {
    const ring = (f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates).flat(2);
    const lons = ring.map((p) => p[0]), lats = ring.map((p) => p[1]);
    map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 60, maxZoom: 9, duration: 700 });
  }
  openCard(`<h2>${esc(f.properties.name)}</h2><small>${list.length} ${list.length === 1 ? "aviso" : "avisos"} vigentes</small>
    <ul>${list.map((a) => `<li><span class="al-chip" style="--c:${LEVEL[a.level][1]}">${LEVEL[a.level][0]}</span> ${esc(a.event)}
      <br><small>${when(a.onset)} → ${when(a.expires)}</small></li>`).join("")}</ul>`);
}

// ------------------------------------------------------------------ listas
function renderKpis() {
  const act = activeAlerts(), ev = windowEvents();
  $("kAvisos").textContent = act.length;
  $("kGraves").textContent = act.filter((a) => LEVEL[a.level][2] >= 2).length;
  $("kEvLabel").textContent = `Eventos · ${S.win === 1 ? "24 h" : S.win + " días"}`;
  $("kEventos").textContent = ev.length;
  $("kSismos").textContent = quakes(ev).length;
}
function groupByEvent(alerts) {
  const m = new Map();
  for (const a of alerts) {
    const key = `${a.level}|${a.event}`;
    const g = m.get(key) || { ...a, zones: new Set(), codes: new Set() };
    for (const ar of a.areas || []) { g.zones.add(ar.name); if (ar.geocodes?.EMMA_ID) g.codes.add(ar.geocodes.EMMA_ID); }
    m.set(key, g);
  }
  return [...m.values()].sort((a, b) => LEVEL[b.level][2] - LEVEL[a.level][2] || b.zones.size - a.zones.size);
}
function tabAvisos() {
  const groups = groupByEvent(shownAlerts());
  S.groupsList = groups;
  if (!groups.length) return `<div class="tp-empty">${activeAlerts().length ? "Ningún aviso con los niveles elegidos." : "Sin avisos vigentes en este momento."}</div>`;
  return groups.slice(0, 150).map((g, i) => {
    const z = [...g.zones];
    return `<button class="tp-item" style="--c:${LEVEL[g.level][1]}" data-g="${i}"><b><em>${LEVEL[g.level][0]}</em> · ${esc(g.event)}</b>
      <span>${esc(z.slice(0, 3).join(", "))}${z.length > 3 ? ` y ${z.length - 3} zonas más` : ""} · hasta ${when(g.expires)}</span></button>`;
  }).join("");
}
function tabEventos() {
  const ev = windowEvents().sort((a, b) => b.started_at.localeCompare(a.started_at));
  if (!ev.length) return `<div class="tp-empty">Sin eventos en este periodo con estos filtros.</div>`;
  return ev.slice(0, 250).map((e) => `<button class="tp-item" style="--c:${typeOf(e)[1]}" data-e="${esc(e.id)}">
    <b><em>${typeOf(e)[0]}${e.magnitude != null ? " M" + e.magnitude : ""}</em> <span class="when">${ago(e.started_at)}</span></b>
    <span>${esc(e.title || e.external_id || "")}</span></button>`).join("");
}
function tabResumen() {
  const ev = windowEvents(), by = {};
  for (const e of ev) by[typeOf(e)[0]] = (by[typeOf(e)[0]] || { n: 0, c: typeOf(e)[1] }), by[typeOf(e)[0]].n++;
  const max = Math.max(1, ...Object.values(by).map((v) => v.n));
  const rows = Object.entries(by).sort((a, b) => b[1].n - a[1].n).map(([name, v]) => `<div class="al-type"><span>${esc(name)}</span>
    <span class="track"><i style="width:${(100 * v.n) / max}%;--c:${v.c}"></i></span><b>${v.n}</b></div>`).join("");
  const days = {};
  for (const e of S.events) { const d = e.started_at.slice(0, 10); days[d] = (days[d] || 0) + 1; }
  const keys = Object.keys(days).sort().slice(-30), top = Math.max(1, ...keys.map((k) => days[k]));
  return `<div class="tp-sec"><h3>Por tipo · ${S.win === 1 ? "24 h" : S.win + " días"}</h3><div class="al-types">${rows || "<p class='tp-note'>Sin eventos.</p>"}</div></div>
    <div class="tp-sec"><h3>Eventos por día · 30 días</h3><div class="al-days" role="img" aria-label="Eventos por día">${keys.map((k) =>
      `<i title="${k}: ${days[k]}" style="height:${(100 * days[k]) / top}%"></i>`).join("")}</div></div>`;
}
function renderList() {
  renderKpis();
  $("nAvisos").textContent = shownAlerts().length;
  $("nEventos").textContent = windowEvents().length;
  document.querySelectorAll(".tp-tabs [data-t]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.t === S.tab)));
  $("list").innerHTML = S.tab === "avisos" ? tabAvisos() : S.tab === "eventos" ? tabEventos() : tabResumen();
  $("list").onclick = (e) => {
    const g = S.groupsList?.[Number(e.target.closest("[data-g]")?.dataset.g)];
    if (g && e.target.closest("[data-g]")) { const code = [...g.codes][0]; if (code) showZone(code, true); return; }
    const id = e.target.closest("[data-e]")?.dataset.e;
    if (id) pickEvent(id, true);
  };
}

// ------------------------------------------------------------------ carga
async function loadAlerts() {
  try {
    const r = await api("/alerts?min_severity=minor");
    S.alerts = r.data.alerts || [];
    $("attrib").dataset.data = (r.meta?.license_notices || []).map((n) => n.text).join(" · ");
    renderAttrib();
  } catch (e) { S.alerts = []; toast("Avisos: " + e.message); }
  draw(); renderList();
}
async function loadEvents() {
  try {
    const from = new Date(Date.now() - 30 * 86400e3).toISOString();
    const r = await api(`/events${qs({ from, limit: 3000 })}`);
    S.events = (r.features || []).map((f) => ({ id: f.id, ...f.properties, lon: f.geometry?.coordinates?.[0], lat: f.geometry?.coordinates?.[1] }));
  } catch (e) { S.events = []; toast("Eventos: " + e.message); }
  $("foot").textContent = `${S.events.length} eventos en 30 días · ${activeAlerts().length} avisos vigentes`;
  draw(); renderList();
}
async function loadZones() {
  try { S.zones = await (await fetch(new URL("v1/plugins/meteoalarm/web/zonas_emma_es.json", document.baseURI))).json(); }
  catch { S.zones = null; }
  draw();
}

// ------------------------------------------------------------------ controles
function syncFilters() {
  document.querySelectorAll("#filters button").forEach((b) => b.setAttribute("aria-pressed",
    String(b.dataset.l ? S.levels[b.dataset.l] : S.groups[b.dataset.g] !== false)));
  document.querySelectorAll("#win button").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.w) === S.win)));
}
function controls() {
  document.querySelectorAll("#base button").forEach((b) => { b.onclick = () => setBase(b.dataset.b); });
  $("win").onclick = (e) => {
    const w = Number(e.target.closest("button")?.dataset.w);
    if (!w) return;
    S.win = w; store.set("dt.alertas.win", w);
    syncFilters(); draw(); renderList();
  };
  $("filters").onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.l) S.levels[b.dataset.l] = !S.levels[b.dataset.l];
    else { const on = S.groups[b.dataset.g] !== false; S.groups[b.dataset.g] = !on; if (b.dataset.g === "agua") S.groups.otros = !on; }
    syncFilters(); draw(); renderList();
  };
  document.querySelectorAll(".tp-tabs [data-t]").forEach((b) => { b.onclick = () => { S.tab = b.dataset.t; renderList(); }; });
  syncFilters();
}

(async () => {
  try { for (const l of (await api("/layers")).data) S.layers[l.id] = l; }
  catch (e) { toast("Capas: " + e.message); }
  const saved = store.get("dt.alertas.base", "sat");
  S.base = BASES[saved] ? saved : "sat";
  maplibregl.setWorkerUrl(new URL("vendor/maplibre-gl-5.0.0/maplibre-gl-csp-worker.js", document.baseURI).href);
  maplibregl.setMaxParallelImageRequests(24);
  map = new maplibregl.Map({ container: "map", style: buildStyle(), center: [-3.7, 40.2], zoom: 5.4, minZoom: 2, maxZoom: 14,
    attributionControl: false, pitchWithRotate: false, dragRotate: false, fadeDuration: 0 });
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  controls();
  renderList();
  map.on("error", (e) => { if (![e.error?.name, e.error?.message].includes("AbortError")) console.error(e.error || e); });
  map.on("load", async () => {
    initLayers();
    setBase(S.base);
    await Promise.all([loadZones(), loadAlerts(), loadEvents()]);
    setInterval(loadAlerts, 180000);
    setInterval(loadEvents, 600000);
  });
})();

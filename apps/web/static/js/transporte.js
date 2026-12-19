// Vista Transporte: el estado de la red (cifras, puntualidad, retrasos, alertas) y los trenes en vivo sobre un mapa 2D ligero.
// Solo raster (sin relieve ni 3D): «Satélite» es la foto de Esri y «Plano» una imagen clara y plana, la más fluida.
import { api, esc, qs, store, toast } from "./api.js";

const $ = (id) => document.getElementById(id);
const DELAYED_S = 300;
const COLOR = { ok: "#30d158", late: "#ff9f0a", cancelled: "#ff453a", unknown: "#8e8e93" };
const LEVEL = { red: ["Grave", "#ff453a", 3], orange: ["Importante", "#ff9f0a", 2], yellow: ["Aviso", "#ffd60a", 1], green: ["Informativo", "#30d158", 0] };
const PRODUCT = { cercanias: "Cercanías / Rodalies / Feve", larga_distancia: "Alta Velocidad / Larga / Media distancia", fgc: "FGC" };
const BASES = {
  sat: { image: "base.esri", labels: "base.esri_labels", max: 19, paint: { "raster-brightness-max": 0.88, "raster-saturation": -0.08 } },
  plano: { image: "base.esri_light", labels: "base.esri_light_labels", max: 16, paint: {} },
};
const S = { trains: [], alerts: [], filter: { cercanias: true, larga_distancia: true, fgc: true, late: false }, q: "", tab: "resumen", sort: "retraso", regions: [], history: [],
  selected: null, base: "sat", layers: {}, lines: [], showLines: true, air: [], apt: [], showAir: true, showApt: true, airAt: null, footTrains: "" };
let map;

const state = (t) => (t.cancelled ? "cancelled" : t.delay_s == null ? "unknown" : t.delay_s >= DELAYED_S ? "late" : "ok");
const delayText = (s) => {
  if (s == null) return "sin dato";
  const m = Math.round(Math.abs(s) / 60);
  return m === 0 ? "a tiempo" : s > 0 ? `+${m} min` : `${m} min antes`;
};
const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }) : "–");
const fold = (s) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const trainName = (t) => t.line || t.label || t.id;

function visible() {
  const q = fold(S.q.trim());
  return S.trains.filter((t) => S.filter[t.product] !== false && (!S.filter.late || state(t) === "late" || t.cancelled)
    && (!q || fold([t.line, t.label, t.commercial_number, t.number, t.stop_name, t.next_stop_name, t.destination_name, t.origin_name].join(" ")).includes(q)));
}

// ------------------------------------------------------------------ mapa
function tiles(id) { return [`/v1/tiles/${id}/{z}/{x}/{y}`]; }

function buildStyle() {
  const sources = {}, layers = [];
  for (const [key, b] of Object.entries(BASES)) {
    for (const [role, id] of [["img", b.image], ["lbl", b.labels]]) {
      sources[`${key}-${role}`] = { type: "raster", tiles: tiles(id), tileSize: 256, maxzoom: S.layers[id]?.max_zoom ?? b.max };
      layers.push({ id: `${key}-${role}`, type: "raster", source: `${key}-${role}`, layout: { visibility: key === S.base ? "visible" : "none" },
        paint: { "raster-fade-duration": 0, ...(role === "img" ? b.paint : {}) } });
    }
  }
  return { version: 8, sources, layers };
}

function setBase(key) {
  S.base = key;
  store.set("dt.transporte.base", key);
  for (const k of Object.keys(BASES)) for (const role of ["img", "lbl"]) map.setLayoutProperty(`${k}-${role}`, "visibility", k === key ? "visible" : "none");
  document.querySelectorAll("#base button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.b === key)));
  const used = BASES[key];
  $("attrib").dataset.base = [S.layers[used.image]?.attribution, S.layers[used.labels]?.attribution].filter(Boolean).join(" · ");
  renderAttrib();
}

function geojson() {
  return { type: "FeatureCollection", features: visible().filter((t) => t.lat != null && t.lon != null).map((t) => ({
    type: "Feature", geometry: { type: "Point", coordinates: [t.lon, t.lat] },
    properties: { id: t.id, c: COLOR[state(t)], s: state(t), p: t.product } })) };
}

function drawTrains() {
  map.getSource("trains")?.setData(geojson());
}

const EMPTY = { type: "FeatureCollection", features: [] };
const lineColor = (c) => (c ? `#${c}` : "#8fa8a0");

// Trazado de las líneas de Cercanías (Renfe no publica el de larga distancia): debajo de los trenes y sin tapar el mapa
function initLines() {
  map.addSource("lines", { type: "geojson", data: EMPTY });
  map.addSource("route-sel", { type: "geojson", data: EMPTY });
  const before = map.getLayer("trains-halo") ? "trains-halo" : undefined;
  map.addLayer({ id: "lines-casing", type: "line", source: "lines", layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#06100d", "line-opacity": 0.55, "line-width": ["interpolate", ["linear"], ["zoom"], 5, 2.2, 10, 4.5, 14, 7] } }, before);
  map.addLayer({ id: "lines", type: "line", source: "lines", layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": ["get", "c"], "line-opacity": 0.85, "line-width": ["interpolate", ["linear"], ["zoom"], 5, 1.2, 10, 2.8, 14, 4.5] } }, before);
  map.addLayer({ id: "route-sel-casing", type: "line", source: "route-sel", layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#fff", "line-opacity": 0.9, "line-width": ["interpolate", ["linear"], ["zoom"], 5, 4, 10, 7, 14, 10] } }, before);
  map.addLayer({ id: "route-sel", type: "line", source: "route-sel", filter: ["all", ["==", ["geometry-type"], "LineString"], ["==", ["get", "approx"], 0]],
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": ["get", "c"], "line-width": ["interpolate", ["linear"], ["zoom"], 5, 2.4, 10, 4.5, 14, 7] } }, before);
  map.addLayer({ id: "route-sel-approx", type: "line", source: "route-sel", filter: ["all", ["==", ["geometry-type"], "LineString"], ["==", ["get", "approx"], 1]],
    layout: { "line-join": "round" },
    paint: { "line-color": ["get", "c"], "line-width": ["interpolate", ["linear"], ["zoom"], 5, 2.4, 10, 4.5, 14, 7], "line-dasharray": [1.6, 1.4] } }, before);
  map.addLayer({ id: "route-stops", type: "circle", source: "route-sel", filter: ["==", ["geometry-type"], "Point"],
    paint: { "circle-color": "#fff", "circle-stroke-color": "#06100d", "circle-stroke-width": 1.4, "circle-radius": 4 } }, before);
}

async function loadLines() {
  try {
    const r = await api("/x/trenes/routes");
    S.lines = (r.data.features || []).filter((f) => f.geometry.coordinates.length > 1);
    map.getSource("lines")?.setData(S.showLines ? { type: "FeatureCollection", features: S.lines.map((f) => ({
      ...f, properties: { ...f.properties, c: lineColor(f.properties.color) } })) } : EMPTY);
  } catch { S.lines = []; }   // sin trazados la vista sigue con los puntos
}

const d2 = (a, b) => (a[0] - b[0]) ** 2 + ((a[1] - b[1]) * Math.cos((a[0] * Math.PI) / 180)) ** 2;
/** El trazado de la misma línea que pasa más cerca del tren (el feed en vivo no dice en qué núcleo está). */
function nearestShape(t) {
  let best = null, bestD = Infinity;
  for (const f of S.lines) {
    if (f.properties.line !== t.line) continue;
    for (const [lon, lat] of f.geometry.coordinates) {
      const d = d2([lat, lon], [t.lat, t.lon]);
      if (d < bestD) { bestD = d; best = f; }
    }
  }
  return bestD < 0.02 ** 2 ? best : null;   // a más de ~2 km del trazado, no se afirma nada
}

/** Resalta por dónde va el tren: el trazado real (Cercanías) o, sin él, los tramos entre las paradas que se conocen. */
function drawRoute(t) {
  const src = map.getSource("route-sel");
  if (!src) return;
  const features = [];
  const shape = t.product === "cercanias" ? nearestShape(t) : null;
  if (shape) {
    features.push({ type: "Feature", properties: { c: lineColor(shape.properties.color), approx: 0 }, geometry: shape.geometry });
  } else if (t.lat != null) {
    const pts = [...(t.route_before || []), [t.lat, t.lon], ...(t.route_after || [])].map(([la, lo]) => [lo, la]);
    if (pts.length > 1) features.push({ type: "Feature", properties: { c: "#5ac8fa", approx: 1 },
      geometry: { type: "LineString", coordinates: pts } });
  }
  for (const [la, lo] of [...(t.route_before || []), ...(t.route_after || [])]) {
    features.push({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [lo, la] } });
  }
  src.setData({ type: "FeatureCollection", features });
  return !!shape;
}

function initTrains() {
  map.addSource("trains", { type: "geojson", data: geojson() });
  map.addLayer({ id: "trains-halo", type: "circle", source: "trains", filter: ["in", ["get", "s"], ["literal", ["late", "cancelled"]]],
    paint: { "circle-color": ["get", "c"], "circle-opacity": 0.28, "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 7, 10, 15, 14, 20] } });
  map.addLayer({ id: "trains", type: "circle", source: "trains",
    paint: { "circle-color": ["get", "c"], "circle-stroke-color": "#06100d", "circle-stroke-width": 1.4,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 3, 8, 5, 12, 8, 15, 11] } });
  map.addLayer({ id: "train-sel", type: "circle", source: "trains", filter: ["==", ["get", "id"], ""],
    paint: { "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#fff", "circle-stroke-width": 2.5,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 9, 10, 15, 14, 20] } });
  map.on("click", "trains", (e) => { const id = e.features[0]?.properties.id; if (id) pick(id, false); });
  map.on("mouseenter", "trains", () => { map.getCanvas().style.cursor = "pointer"; });
  map.on("mouseleave", "trains", () => { map.getCanvas().style.cursor = ""; });
  map.on("click", (e) => { if (!map.queryRenderedFeatures(e.point, { layers: ["trains", "air", "apt"].filter((l) => map.getLayer(l)) }).length) closeCard(); });
}

// ------------------------------------------------------------------ aviones y aeropuertos (adsb.lol y NOAA; en Pages, la última instantánea)
function iconImage(draw, size = 48) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  draw(g, size);
  return g.getImageData(0, 0, size, size);
}
const planeShape = (fill) => (g, n) => {
  g.translate(n / 2, n / 2); g.scale(n / 48, n / 48);
  g.beginPath();
  g.moveTo(0, -20); g.lineTo(4, -6); g.lineTo(20, 4); g.lineTo(20, 8); g.lineTo(4, 4); g.lineTo(3, 14); g.lineTo(8, 18); g.lineTo(8, 21);
  g.lineTo(0, 19); g.lineTo(-8, 21); g.lineTo(-8, 18); g.lineTo(-3, 14); g.lineTo(-4, 4); g.lineTo(-20, 8); g.lineTo(-20, 4); g.lineTo(-4, -6);
  g.closePath();
  g.fillStyle = fill; g.fill(); g.lineWidth = 2.4; g.strokeStyle = "#06100d"; g.stroke();
};
const towerShape = (g, n) => {
  g.beginPath(); g.arc(n / 2, n / 2, n * 0.3, 0, Math.PI * 2);
  g.fillStyle = "#e6f2ee"; g.fill(); g.lineWidth = 3; g.strokeStyle = "#06100d"; g.stroke();
  g.fillStyle = "#06100d"; g.fillRect(n * 0.44, n * 0.3, n * 0.12, n * 0.4); g.fillRect(n * 0.3, n * 0.44, n * 0.4, n * 0.12);
};

function initAir() {
  map.addImage("plane", iconImage(planeShape("#ffd60a")), { pixelRatio: 2 });
  map.addImage("plane-mil", iconImage(planeShape("#ff453a")), { pixelRatio: 2 });
  map.addImage("airport", iconImage(towerShape), { pixelRatio: 2 });
  map.addSource("air", { type: "geojson", data: EMPTY });
  map.addSource("apt", { type: "geojson", data: EMPTY });
  map.addLayer({ id: "apt", type: "symbol", source: "apt", layout: { "icon-image": "airport", "icon-allow-overlap": true,
    "icon-size": ["interpolate", ["linear"], ["zoom"], 4, 0.45, 9, 0.8, 13, 1.1] } });
  map.addLayer({ id: "air", type: "symbol", source: "air", layout: { "icon-image": ["get", "icon"], "icon-rotate": ["get", "hd"],
    "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-size": ["interpolate", ["linear"], ["zoom"], 4, 0.4, 9, 0.7, 13, 1] } });
  for (const l of ["air", "apt"]) {
    map.on("click", l, (e) => { const id = e.features[0]?.properties.id; if (id) (l === "air" ? pickAir : pickApt)(id); });
    map.on("mouseenter", l, () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", l, () => { map.getCanvas().style.cursor = ""; });
  }
}
function drawAir() {
  map.getSource("air")?.setData(!S.showAir ? EMPTY : { type: "FeatureCollection", features: S.air.filter((a) => !a.on_ground).map((a) => ({
    type: "Feature", geometry: { type: "Point", coordinates: [a.lon, a.lat] },
    properties: { id: a.id, icon: a.military ? "plane-mil" : "plane", hd: a.heading_deg || 0 } })) });
  map.getSource("apt")?.setData(!S.showApt ? EMPTY : { type: "FeatureCollection", features: S.apt.map((a) => ({
    type: "Feature", geometry: { type: "Point", coordinates: [a.lon, a.lat] }, properties: { id: a.icao } })) });
}
async function loadAir() {
  try {
    const d = (await api("/tracks?type=aircraft")).data;
    S.air = d.items || []; S.airAt = d.updated_at;
  } catch { S.air = []; }   // sin aviones (fuente caída o sin cupo) el resto de la vista sigue igual
  drawAir();
  renderFoot();
}
async function loadApt() {
  try { S.apt = (await api("/x/aeropuertos")).data.items || []; } catch { S.apt = []; }
  drawAir();
}
const meters = (m) => (m == null ? "–" : `${Math.round(m).toLocaleString("es-ES")} m`);
function showCard(html) {
  $("card").hidden = false;
  $("card").innerHTML = `<button class="x" aria-label="Cerrar">×</button>${html}`;
  $("card").querySelector(".x").onclick = closeCard;
}
function pickAir(id) {
  const a = S.air.find((x) => x.id === id);
  if (!a) return;
  closeCard();
  showCard(`<h2>${esc(a.label || a.id)} ${a.military ? '<span class="tp-pill">MILITAR</span>' : ""}</h2>
    <small>${esc([a.type, a.registration].filter(Boolean).join(" · ") || "Avión")} · adsb.lol</small>
    <dl><dt>Altitud</dt><dd>${meters(a.alt_m)}</dd>
    <dt>Velocidad</dt><dd>${a.speed_ms != null ? Math.round(a.speed_ms * 3.6) + " km/h" : "–"}</dd>
    <dt>Rumbo</dt><dd>${a.heading_deg != null ? Math.round(a.heading_deg) + "°" : "–"}</dd>
    ${a.emergency ? `<dt>Emergencia</dt><dd style="color:#ff453a">${esc(a.emergency)}</dd>` : ""}
    <dt>Medido</dt><dd>${hhmm(S.airAt)}</dd></dl>`);
}
function pickApt(icao) {
  const a = S.apt.find((x) => x.icao === icao);
  if (!a) return;
  closeCard();
  const m = a.metar;
  showCard(`<h2>${esc(a.name || a.icao)}</h2><small>${esc([a.iata, a.icao].filter(Boolean).join(" · "))} · aeropuerto</small>
    <dl>${m ? `<dt>Condiciones</dt><dd>${esc(m.category || "–")}</dd>
    <dt>Viento</dt><dd>${m.wind_dir_deg != null ? Math.round(m.wind_dir_deg) + "° · " : ""}${m.wind_ms != null ? Math.round(m.wind_ms * 3.6) + " km/h" : "–"}</dd>
    <dt>Visibilidad</dt><dd>${m.visibility_m != null ? (m.visibility_m / 1000).toFixed(1) + " km" : "–"}</dd>
    <dt>Temperatura</dt><dd>${m.temp_c ?? "–"} °C</dd>` : `<dt>METAR</dt><dd>sin lectura reciente</dd>`}</dl>`);
}

// ------------------------------------------------------------------ ficha de un tren
function pick(id, fly) {
  const t = S.trains.find((x) => x.id === id);
  if (!t) return;
  S.selected = id;
  map.setFilter("train-sel", ["==", ["get", "id"], id]);
  if (fly && t.lat != null) map.flyTo({ center: [t.lon, t.lat], zoom: Math.max(map.getZoom(), 9), speed: 1.4 });
  const st = state(t);
  const real = drawRoute(t);
  $("card").hidden = false;
  $("card").innerHTML = `<button class="x" aria-label="Cerrar">×</button>
    <h2>${esc(trainName(t))} ${t.cancelled ? '<span class="tp-pill">CANCELADO</span>' : ""}</h2>
    <small>${esc(t.commercial_number ? "tren " + t.commercial_number : t.label || "")} · ${esc(PRODUCT[t.product] || t.product)}</small>
    <dl><dt>Retraso</dt><dd style="color:${COLOR[st]};font-weight:600">${esc(delayText(t.delay_s))}</dd>
    <dt>Estado</dt><dd>${esc({ stopped: "parado en", arriving: "llegando a", moving: "en ruta hacia" }[t.status] || "cerca de")} ${esc(t.stop_name || t.stop_id || "–")}</dd>
    <dt>Siguiente</dt><dd>${esc(t.next_stop_name || t.next_stop_id || "–")}${t.next_stop_at ? " · " + hhmm(t.next_stop_at) : ""}</dd>
    ${t.origin_name || t.destination_name ? `<dt>Trayecto</dt><dd>${esc(t.origin_name || "–")} → ${esc(t.destination_name || "–")}</dd>` : ""}
    ${t.prev_stop_name ? `<dt>Ha pasado por</dt><dd>${esc(t.prev_stop_name)}</dd>` : ""}
    <dt>Recorrido</dt><dd>${real ? "trazado real de la línea" : (t.route_before?.length || t.route_after?.length) ? "aproximado entre paradas (Renfe no publica el trazado)" : "sin datos de recorrido"}</dd>
    ${t.accessible != null ? `<dt>Accesible</dt><dd>${t.accessible ? "sí" : "no"}</dd>` : ""}
    ${t.track ? `<dt>Vía</dt><dd>${esc(t.track)}</dd>` : ""}${t.unit ? `<dt>Material</dt><dd>${esc(t.unit)}</dd>` : ""}
    <dt>Medido</dt><dd>${hhmm(t.updated_at)}</dd></dl>`;
  $("card").querySelector(".x").onclick = closeCard;
}
function closeCard() {
  S.selected = null;
  map?.getSource("route-sel")?.setData(EMPTY);
  $("card").hidden = true;
  map?.setFilter("train-sel", ["==", ["get", "id"], ""]);
}

// ------------------------------------------------------------------ cifras de la red
const percentile = (xs, p) => {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor(p * s.length))];
};
const minutes = (s) => (s == null ? "–" : `${Math.round(s / 60)} min`);

function renderKpis() {
  const total = S.trains.length, late = S.trains.filter((t) => state(t) === "late").length, cancelled = S.trains.filter((t) => t.cancelled).length;
  $("kTotal").textContent = total || "–";
  $("kLate").textContent = total ? late : "–";
  $("kLatePct").textContent = total ? `${Math.round((100 * late) / total)} %` : "";
  $("kCancel").textContent = total ? cancelled : "–";
  const delays = S.trains.filter((t) => !t.cancelled && (t.delay_s ?? 0) > 0).map((t) => t.delay_s);
  $("kP90").textContent = delays.length ? minutes(percentile(delays, 0.9)) : total ? "0 min" : "–";
}

// ------------------------------------------------------------------ puntualidad (series de los últimos 2 días)
const NUCLEO = { asturias: "Asturias", barcelona: "Rodalies de Catalunya", bilbao: "Bilbao", madrid: "Madrid", malaga: "Málaga", sevilla: "Sevilla",
  valencia: "València", zaragoza: "Zaragoza", santander: "Cantabria", murcia: "Murcia / Alicante", cadiz: "Cádiz", "san-sebastian": "San Sebastián" };
const SERVICIO = { "es-cercanias": "Cercanías", "es-larga-distancia": "Alta velocidad y larga distancia", "es-fgc": "FGC" };
const regionName = (r) => SERVICIO[r] || NUCLEO[r.replace(/^nucleo-/, "")] || r.replace(/^nucleo-/, "").replace(/-/g, " ");

async function loadSeries() {
  const from = new Date(Date.now() - 48 * 3600e3).toISOString();
  try {
    const [count, delayed] = await Promise.all([api(`/series/trains.count${qs({ from })}`), api(`/series/trains.delayed${qs({ from })}`)]);
    const latest = (rows) => {
      const m = {};
      for (const r of rows) if (!m[r.region] || r.t > m[r.region].t) m[r.region] = r;
      return m;
    };
    const c = latest(count.data), d = latest(delayed.data);
    S.regions = Object.keys(c).map((region) => ({ region, trains: c[region].v, late: d[region]?.v ?? 0 }));
    const total = {};
    for (const [rows, key] of [[count.data, "n"], [delayed.data, "late"]]) {
      for (const r of rows) if (SERVICIO[r.region]) (total[r.t] ||= { t: r.t, n: 0, late: 0 })[key] += r.v;
    }
    S.history = Object.values(total).filter((p) => p.n > 0).sort((a, b) => a.t.localeCompare(b.t)).map((p) => ({ t: p.t, pct: (100 * p.late) / p.n }));
  } catch {
    S.regions = []; S.history = [];
  }
  renderList();
}

function sparkline(points) {
  const span = points.length > 1 ? Date.parse(points.at(-1).t) - Date.parse(points[0].t) : 0;
  if (points.length < 4 || span < 30 * 60e3) return `<p class="tp-note">Aún no hay histórico suficiente: se va acumulando con cada lectura.</p>`;
  const W = 340, H = 70, max = Math.max(10, ...points.map((p) => p.pct));
  const t0 = Date.parse(points[0].t), t1 = Date.parse(points.at(-1).t) || t0 + 1;
  const xy = points.map((p) => [((Date.parse(p.t) - t0) / (t1 - t0 || 1)) * W, H - 4 - (p.pct / max) * (H - 10)]);
  const line = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  const last = points.at(-1).pct;
  return `<svg class="tp-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Trenes con retraso, últimas 48 horas">
      <path class="area" d="${line}L${W},${H}L0,${H}Z"/><path class="line" d="${line}"/></svg>
    <p class="tp-note">Trenes con retraso (≥ 5 min): ahora ${last.toFixed(1)} % · máximo de 48 h ${max.toFixed(1)} %.</p>`;
}

function regionTable(rows, title) {
  if (!rows.length) return "";
  const body = rows.sort((a, b) => b.trains - a.trains).map((r) => {
    const punctual = r.trains ? 100 - (100 * r.late) / r.trains : 100;
    const cls = punctual < 80 ? "bad" : punctual < 92 ? "low" : "";
    return `<tr><td>${esc(regionName(r.region))}</td><td class="num">${r.trains}</td><td class="num">${r.late}</td>
      <td class="num"><span class="bar ${cls}" style="width:${Math.max(2, punctual * 0.5)}px"></span> ${Math.round(punctual)} %</td></tr>`;
  }).join("");
  return `<div class="tp-sec"><h3>${title}</h3><table class="tp-tbl"><thead><tr><th>Zona</th><th class="num">Trenes</th><th class="num">Retraso</th><th class="num">Puntual</th></tr></thead>
    <tbody>${body}</tbody></table></div>`;
}

// ------------------------------------------------------------------ listados laterales
function alertItems() {
  const items = S.alerts.filter((a) => a.class).map((a) => ({ ...a, lv: LEVEL[a.class.level] || LEVEL.green }));
  const cancelled = S.trains.filter((t) => t.cancelled).length;
  if (cancelled >= 5) items.push({ id: "_cancel", text: `${cancelled} trenes cancelados ahora mismo en toda la red.`, where: "Toda la red", lv: LEVEL.orange, cancelled: true });
  return items.sort((a, b) => b.lv[2] - a.lv[2] || String(b.start || "").localeCompare(String(a.start || "")));
}
function lateTrains() {
  return visible().filter((t) => t.cancelled || (t.delay_s ?? 0) >= DELAYED_S)
    .sort((a, b) => Number(b.cancelled) - Number(a.cancelled) || (b.delay_s ?? 0) - (a.delay_s ?? 0));
}
const lateRow = (t) => `<button class="tp-item" style="--c:${COLOR[state(t)]}" data-t="${esc(t.id)}">
  <b>${esc(trainName(t))} <em>${t.cancelled ? "cancelado" : esc(delayText(t.delay_s))}</em></b>
  <span>${esc(t.destination_name ? "hacia " + t.destination_name : t.stop_name || PRODUCT[t.product] || "")}</span></button>`;
const alertRow = (a, i) => `<button class="tp-item" style="--c:${a.lv[1]}" data-a="${i}">
  <b><em>${a.lv[0]}</em> · ${esc(a.where || "Renfe")}</b><span>${esc(String(a.text).slice(0, 220))}</span></button>`;

function tabResumen(alerts, late) {
  const services = (S.regions || []).filter((r) => SERVICIO[r.region]), nucleos = (S.regions || []).filter((r) => r.region.startsWith("nucleo-"));
  const worst = late.slice(0, 3).map(lateRow).join("");
  const grave = alerts.filter((a) => a.lv[2] >= 2).slice(0, 2).map((a) => alertRow(a, alerts.indexOf(a))).join("");
  return `<div class="tp-sec"><h3>Trenes con retraso · 48 h</h3>${sparkline(S.history || [])}</div>
    ${worst || grave ? `<div class="tp-sec"><h3>Lo más importante ahora</h3>${grave}${worst}</div>` : ""}
    ${regionTable(services.map((r) => ({ ...r })), "Por servicio")}${regionTable(nucleos.map((r) => ({ ...r })), "Por núcleo de Cercanías")}
    ${(S.regions || []).length ? "" : `<p class="tp-note">Las cifras por núcleo y servicio aparecerán cuando haya series guardadas.</p>`}`;
}

function tabTrenes() {
  const rows = visible().filter((t) => t.lat != null);
  const key = S.sort;
  rows.sort(key === "linea" ? (a, b) => String(trainName(a)).localeCompare(String(trainName(b)), "es", { numeric: true })
    : (a, b) => Number(b.cancelled) - Number(a.cancelled) || (b.delay_s ?? -1e9) - (a.delay_s ?? -1e9));
  const body = rows.slice(0, 300).map((t) => `<tr data-t="${esc(t.id)}"><td>${esc(trainName(t))}</td>
    <td>${esc({ cercanias: "Cercanías", larga_distancia: "AV/LD", fgc: "FGC" }[t.product] || t.product)}</td>
    <td class="num" style="color:${COLOR[state(t)]}">${t.cancelled ? "cancel." : esc(delayText(t.delay_s))}</td></tr>`).join("");
  return `<table class="tp-tbl"><thead><tr><th><button data-sort="linea">Línea ${key === "linea" ? "▾" : ""}</button></th><th>Servicio</th>
    <th class="num"><button data-sort="retraso">Retraso ${key === "retraso" ? "▾" : ""}</button></th></tr></thead><tbody>${body}</tbody></table>
    ${rows.length > 300 ? `<p class="tp-note">Se muestran 300 de ${rows.length}: usa el buscador o los filtros.</p>` : ""}`;
}

function renderList() {
  const alerts = alertItems(), late = lateTrains();
  $("nAvisos").textContent = alerts.length;
  $("nRetrasos").textContent = late.length;
  renderKpis();
  document.querySelectorAll(".tp-tabs [data-t]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.t === S.tab)));
  const box = $("list");
  if (S.tab === "resumen") box.innerHTML = tabResumen(alerts, late);
  else if (S.tab === "avisos") {
    box.innerHTML = alerts.length ? alerts.slice(0, 120).map(alertRow).join("") : `<div class="tp-empty">Sin alertas ni incidencias en la red ahora mismo.</div>`;
  } else if (S.tab === "retrasos") {
    box.innerHTML = late.length ? late.slice(0, 200).map(lateRow).join("") : `<div class="tp-empty">Ningún tren con retraso con estos filtros.</div>`;
  } else box.innerHTML = tabTrenes();
  box.onclick = (e) => {
    const sort = e.target.closest("[data-sort]")?.dataset.sort;
    if (sort) { S.sort = sort; return renderList(); }
    const id = e.target.closest("[data-t]")?.dataset.t;
    if (id) return pick(id, true);
    const a = alerts[Number(e.target.closest("[data-a]")?.dataset.a)];
    if (a?.lat != null) map.flyTo({ center: [a.lon, a.lat], zoom: 10, speed: 1.4 });
    else if (a?.cancelled) { S.filter.late = true; syncFilters(); drawTrains(); renderList(); }
  };
}

// ------------------------------------------------------------------ datos
function renderAttrib() {
  const el = $("attrib");
  el.textContent = [el.dataset.trains, el.dataset.base].filter(Boolean).join(" · ");
}

function renderFoot() {
  $("foot").textContent = [S.footTrains, S.air.length ? `${S.air.length} aviones · medido ${hhmm(S.airAt)}` : ""].filter(Boolean).join(" · ");
}

async function loadTrains() {
  try {
    const r = await api("/x/trenes/trains");
    S.trains = r.data.items || [];
    const failed = Object.keys(r.data.errors || {});
    S.footTrains = `${visible().length} de ${S.trains.length} trenes · medido ${hhmm(r.data.updated_at)}`
      + (failed.length ? ` · sin datos de ${failed.map((p) => PRODUCT[p] || p).join(", ")}` : "");
    renderFoot();
    $("attrib").dataset.trains = (r.meta?.license_notices || []).map((n) => n.text).join(" · ");
    renderAttrib();
    drawTrains();
    if (S.selected) pick(S.selected, false);
  } catch (e) {
    S.trains = [];
    drawTrains();
    S.footTrains = `Sin datos de trenes: ${e.message}`;
    renderFoot();
  }
  renderList();
}
async function loadAlerts() {
  try { S.alerts = (await api("/x/trenes/alerts")).data.items || []; }
  catch { S.alerts = []; }
  renderList();
}

// ------------------------------------------------------------------ controles
function syncFilters() {
  document.querySelectorAll("#filters button").forEach((b) => b.setAttribute("aria-pressed",
    String(b.dataset.p ? S.filter[b.dataset.p] !== false : b.dataset.lines !== undefined ? S.showLines
      : b.dataset.air !== undefined ? S.showAir : b.dataset.apt !== undefined ? S.showApt : S.filter.late)));
}

function controls() {
  document.querySelectorAll("#base button").forEach((b) => { b.onclick = () => setBase(b.dataset.b); });
  $("filters").onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.lines !== undefined) { S.showLines = !S.showLines; b.setAttribute("aria-pressed", String(S.showLines)); loadLines(); return; }
    if (b.dataset.air !== undefined) { S.showAir = !S.showAir; b.setAttribute("aria-pressed", String(S.showAir)); drawAir(); return; }
    if (b.dataset.apt !== undefined) { S.showApt = !S.showApt; b.setAttribute("aria-pressed", String(S.showApt)); drawAir(); return; }
    if (b.dataset.p) S.filter[b.dataset.p] = S.filter[b.dataset.p] === false;
    else S.filter.late = !S.filter.late;
    syncFilters(); drawTrains(); renderList();
  };
  let timer;
  $("q").oninput = (e) => { clearTimeout(timer); timer = setTimeout(() => { S.q = e.target.value; drawTrains(); renderList(); }, 180); };
  document.querySelectorAll(".tp-tabs [data-t]").forEach((b) => { b.onclick = () => { S.tab = b.dataset.t; renderList(); }; });
}

(async () => {
  try { for (const l of (await api("/layers")).data) S.layers[l.id] = l; }
  catch (e) { toast("Capas: " + e.message); }
  const saved = store.get("dt.transporte.base", "sat");
  S.base = BASES[saved] ? saved : "sat";
  maplibregl.setWorkerUrl(new URL("vendor/maplibre-gl-5.0.0/maplibre-gl-csp-worker.js", document.baseURI).href);
  maplibregl.setMaxParallelImageRequests(24);
  map = new maplibregl.Map({ container: "map", style: buildStyle(), center: [-3.7, 40.2], zoom: 5.4, minZoom: 3, maxZoom: 17,
    maxBounds: [[-30, 20], [20, 52]], attributionControl: false, pitchWithRotate: false, dragRotate: false, fadeDuration: 0 });
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  controls();
  renderList();
  loadSeries();
  setInterval(loadSeries, 600000);
  map.on("error", (e) => { if (![e.error?.name, e.error?.message].includes("AbortError")) console.error(e.error || e); });
  map.on("load", () => {
    initTrains();
    initLines();
    initAir();
    setBase(S.base);
    loadLines(); loadTrains(); loadAlerts(); loadAir(); loadApt();
    setInterval(loadTrains, 30000);
    setInterval(loadAir, 30000);
    setInterval(loadApt, 600000);
    setInterval(loadAlerts, 180000);
  });
})();

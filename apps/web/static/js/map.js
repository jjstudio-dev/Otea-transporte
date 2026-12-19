// Mapa situacional: dos motores (Cesium 3D / MapLibre 2D) sobre la misma API.
// Las capas de datos de los plugins (aviones, satélites…) llegan en tiempo de ejecución (plugins.js):
// cada una devuelve "marcas" genéricas que este shell dibuja igual en los dos motores.
// La vista (motor, cámara, capas, horas y superposiciones) va en la URL: el enlace se puede compartir.
import "./canvas-clean.js";
import { api, esc, fmtTime, qs, store, toast } from "./api.js";
import { helpers, loadWebPlugins, registry } from "./plugins.js";
import { MAP3D_DEFAULTS, makeTerrariumProvider } from "./terrain.js";
import { EDITION_MAP, allProfiles, matching, usable } from "./profiles.js";
import { CESIUM_PROJECT, MAPLIBRE_PROJECT, createWind, spawnRect } from "./wind.js";

const $ = (id) => document.getElementById(id);
const GROUP_LABEL = { base: "Mapa base", satellite: "Satélite", clouds: "Nubes y satélite meteorológico",
  precip: "Lluvia y rayos", ocean: "Mar", air: "Aire, humo y polvo", snow: "Nieve", alerts: "Avisos", water: "Agua e inundaciones",
  labels: "Nombres y fronteras" };
const GROUP_ORDER = ["base", "satellite", "clouds", "precip", "alerts", "water", "ocean", "air", "snow"];
// Los nombres van siempre encima de todo y solo en 3D: el mapa vectorial del 2D ya trae los suyos
const LABELS = "labels";
const TIER1 = [{ name: "Península y Baleares", box: [-10.5, 35, 5, 44.5] }, { name: "Canarias", box: [-18.5, 27.3, -13, 29.6] }];
const EVENT_COLOR = { earthquake: "#ff8c42", fire: "#ff3b30", tropical_cyclone: "#bf5af2", storm: "#bf5af2", volcano: "#ff2d55",
  flood: "#0a84ff", drought: "#d4a017", dust: "#c8a165", road_incident: "#ff9f0a", other: "#aaaaaa" };
// Superposiciones del core (datos genéricos de /v1). Las de los plugins se añaden al cargar.
const OVERLAYS = {
  locations: { label: "Mis ubicaciones", on: true },
  quakes: { label: "Terremotos (7 días)", on: false },
  events: { label: "Incendios, ciclones, volcanes… (30 días)", on: false },
  regions: { label: "Zona prioritaria España", on: true },
};
const PLUGIN_OV = {};  // id -> definición del plugin (load, mark, pick, refreshMs…)
// Perfiles del mapa base: qué capas de «base» y de nombres se encienden. «Mapa claro» en 2D es el mapa
// vectorial del estilo (más nítido que cualquier raster), así que allí su capa raster no se dibuja.
const PROFILES = {
  satelite: { base: ["base.esri"], labels: ["base.esri_labels"], shade: 0.3,
    note: "Foto de satélite nítida (Esri, fechas distintas por zona) con nombres y fronteras." },
  terreno: { base: ["base.s2cloudless_2025"], labels: ["base.esri_labels"], shade: 0.6,
    note: "Mosaico Sentinel-2 sin nubes de un año entero (no es la foto de hoy), con el relieve marcado. Puedes cambiar de año." },
  claro: { base: ["base.esri_light"], labels: ["base.esri_light_labels"], shade: 0.15,
    note: "Fondo neutro y claro para leer los datos que van encima." },
};
const VECTOR_2D = "base.esri_light";// Detalle de cerca (M2): en España, la ortofoto PNOA del IGN (25 cm, ortorrectificada) entra sobre la foto
// de Esri a partir de z15 con un fundido; fuera, sigue Esri. No sustituye a Esri: lo completa donde hay cobertura.
const DETAIL = { id: "base.pnoa", from: 14, full: 15.5, boxes: [[-9.6, 35.1, 4.6, 44.0], [-18.4, 27.5, -13.2, 29.6]],
  under: "base.esri" };
// Capas que solo cubren España: el panel lo dice y avisa si la vista cae fuera
const SPAIN_ONLY = ["base.pnoa", "inundables."];
const inSpain = (box) => DETAIL.boxes.some(([w, s, e, n]) => box[0] < e && box[2] > w && box[1] < n && box[3] > s);
// Perfiles de calidad (M2), por dispositivo; Ajustes → Apariencia usa la misma preferencia (battery,
// balanced, max). En «Automática», si va a menos de ~25 fps al moverse o al animar, se quita primero lo que adorna y
// después la nitidez: 1) antialiasing, atmósfera del suelo, edificios 3D y la mitad de las partículas; 2) resolución
// 1×; 3) teselas menos finas. Cada escalón se dice en el panel y «Restablecer» vuelve al principio.
const QUALITY = {
  battery: { label: "Ahorro", res: 1, msaa: 1, sse: 3, wind: 16384, buildings: false, groundAtm: false, terrain2d: false },
  balanced: { label: "Automática", res: 1.5, msaa: 4, sse: 2, wind: 50176, buildings: true, groundAtm: true, terrain2d: true },
  max: { label: "Alta", res: 2, msaa: 4, sse: 1.5, wind: 65536, buildings: true, groundAtm: true, terrain2d: true },
};
const DEGRADE = ["", "sin antialiasing, atmósfera del suelo ni edificios 3D, y la mitad de partículas", "resolución 1×",
  "teselas menos finas"];
const Q = { level: 0, since: performance.now() };
const pref3d = () => ({ ...MAP3D_DEFAULTS, ...store.get("dt.map3d", {}) });
const qualityKey = () => (QUALITY[pref3d().quality] ? pref3d().quality : "balanced");
function qualityNow() {
  const q = { ...QUALITY[qualityKey()] };
  if (qualityKey() !== "balanced") return q;
  if (Q.level >= 1) Object.assign(q, { msaa: 1, groundAtm: false, buildings: false, wind: 25600 });
  if (Q.level >= 2) q.res = 1;
  if (Q.level >= 3) q.sse = 3;
  return q;
}
/** Un escalón menos en «Automática» (nunca en los primeros 8 s: al arrancar, las teselas lo frenan todo). */
function degrade() {
  if (qualityKey() !== "balanced" || Q.level >= 3 || performance.now() - Q.since < 8000) return;
  Q.level += 1; Q.since = performance.now();
  applyQuality();
}
function applyQuality() { E3.applyQuality(); E2.applyQuality(); renderQuality(); }
function setQuality(key) {
  store.set("dt.map3d", { ...store.get("dt.map3d", {}), quality: key });
  Q.level = 0; Q.since = performance.now();
  applyQuality();
}
function renderQuality() {
  const key = qualityKey();
  document.querySelectorAll("#qualitySeg button").forEach((b) => {
    b.classList.toggle("on", b.dataset.q === key); b.setAttribute("aria-pressed", String(b.dataset.q === key));
  });
  const note = $("qualityNote");
  if (!note) return;
  note.innerHTML = key === "balanced" && Q.level
    ? `Reducida para ir fluida: ${esc(DEGRADE.slice(1, Q.level + 1).join("; "))}. <button id="qualityReset">Restablecer</button>`
    : esc({ battery: "Menos resolución y efectos: gasta menos batería y datos.", balanced: "Se ajusta sola si el equipo no llega.",
      max: "Toda la resolución de la pantalla y teselas más finas (más datos)." }[key]);
  $("qualityReset")?.addEventListener("click", () => { Q.level = 0; Q.since = performance.now(); applyQuality(); });
}
/** Mide los fotogramas mientras algo se mueve: por debajo de 25 fps durante 4 s, un escalón menos. */
function frameMeter() {
  let frames = 0, since = 0;
  return (active) => {
    const now = performance.now();
    if (!active) { frames = 0; since = 0; return; }
    if (!since) since = now;
    frames += 1;
    if (now - since < 4000) return;
    if (frames / ((now - since) / 1000) < 25) degrade();
    frames = 0; since = now;
  };
}
const detailOn = () => store.get("dt.map.detail", true) && has(DETAIL.id) && !!S.on[DETAIL.under] && !S.on[DETAIL.id];
// Forma por tipo de objeto, además del color: se distinguen sin depender solo de él
const EVENT_SHAPE = { earthquake: "circle", fire: "triangle", volcano: "triangle", tropical_cyclone: "diamond", storm: "diamond",
  flood: "square", drought: "square", dust: "diamond", road_incident: "square", other: "circle" };
// Movimiento reducido: el del sistema o el de la apariencia de la V2 (Ajustes → «Reducir movimiento»)
const REDUCED = () => matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduced";

// Arranque depurado (v2): solo lo esencial encendido, el resto a un clic. Se aplica una vez a quien ya tenía capas guardadas
const DEFAULTS_VERSION = 2;
if (store.get("dt.map.defaults", 0) < DEFAULTS_VERSION) {
  store.set("dt.map.on", {}); store.set("dt.map.ov", {}); store.set("dt.map.defaults", DEFAULTS_VERSION);
}

const S = {
  view: "3d", lon: -6.5, lat: 37, height: 3200000, bearing: 0, pitch: 0, layers: [], on: store.get("dt.map.on", {}), time: {},
  overlays: {}, data: { locations: [], quakes: [], events: [] }, sensor: "none",
  sel: null,    // lo seleccionado: { lon, lat, label, overlay?, id? }; se conserva al cambiar 2D/3D
};

// Zoom de MapLibre (teselas de 512 px) ↔ distancia de la cámara 3D que enseña la misma franja vertical en esta
// pantalla: alto × metros por píxel = 2 · distancia · tan(campo vertical / 2). El campo de 60° de Cesium es el del
// lado largo, así que en horizontal el vertical es menor.
function viewHeightPx() {
  const el = document.querySelector("#view3d:not(.hidden), #view2d:not(.hidden)");
  return el?.clientHeight || innerHeight;
}
function fovy() {
  const el = document.querySelector("#view3d:not(.hidden), #view2d:not(.hidden)"), aspect = el ? el.clientWidth / Math.max(1, el.clientHeight) : 1;
  return aspect > 1 ? 2 * Math.atan(Math.tan(Math.PI / 6) / aspect) : Math.PI / 3;
}
const metersAcross = (lat) => viewHeightPx() * 40075016.686 * Math.max(0.01, Math.cos(lat * Math.PI / 180)) / 512 / (2 * Math.tan(fovy() / 2));
function zoomToHeight(z, lat) { return metersAcross(lat) / Math.pow(2, z); }
function heightToZoom(h, lat) { return Math.max(0, Math.log2(metersAcross(lat) / h)); }
const status = (t) => ($("status").textContent = t);

// ------------------------------------------------------------------ estado en la URL (enlace compartible)
// #lat,lon,zoom[,rumbo,inclinación];v=3d|2d;l=capa1,capa2;t=capa@hora|…;o=superposición1,…;p=lat,lon (punto elegido)
// (los tres números solos también valen)
function readUrlState() {
  const [cam, ...parts] = location.hash.slice(1).split(";");
  const [lat, lon, zoom, bearing, pitch] = cam.split(",").map(Number);
  const st = {};
  if (Number.isFinite(lat) && Number.isFinite(lon)) Object.assign(st, { lat, lon, zoom: Number.isFinite(zoom) ? zoom : 7,
    bearing: Number.isFinite(bearing) ? bearing : 0, pitch: Number.isFinite(pitch) ? Math.min(70, Math.max(0, pitch)) : 0 });
  for (const p of parts) {
    const [k, v = ""] = p.split("=");
    const list = decodeURIComponent(v).split(",").filter(Boolean);
    if (k === "v" && ["2d", "3d"].includes(v)) st.view = v;
    if (k === "l") st.layers = list;
    if (k === "o") st.overlays = list;
    if (k === "pf") st.use = v;
    if (k === "t") st.time = Object.fromEntries(decodeURIComponent(v).split("|").map((x) => x.split("@")).filter((x) => x.length === 2));
    if (k === "p") { const [plat, plon] = list.map(Number); if (Number.isFinite(plat) && Number.isFinite(plon)) st.point = [plat, plon]; }
  }
  return st;
}
let urlTimer = null;
function writeUrlState() {
  clearTimeout(urlTimer);
  urlTimer = setTimeout(() => {
    saveCamera();
    const zoom = heightToZoom(S.height, S.lat).toFixed(2);
    const turn = Math.abs(S.bearing) > 0.5 || S.pitch > 0.5 ? `,${S.bearing.toFixed(1)},${S.pitch.toFixed(1)}` : "";
    const layers = S.layers.filter((l) => S.on[l.id]).map((l) => l.id);
    const times = Object.entries(S.time).filter(([id]) => S.on[id]).map(([id, t]) => `${id}@${t}`);
    const ov = Object.entries(S.overlays).filter(([, on]) => on).map(([k]) => k);
    const point = S.sel?.kind === "point" ? `;p=${S.sel.lat.toFixed(4)},${S.sel.lon.toFixed(4)}` : "";
    const hash = `#${S.lat.toFixed(4)},${S.lon.toFixed(4)},${zoom}${turn};v=${S.view};l=${encodeURIComponent(layers.join(","))}` +
      (times.length ? `;t=${encodeURIComponent(times.join("|"))}` : "") + `;o=${encodeURIComponent(ov.join(","))}` +
      (S.use ? `;pf=${encodeURIComponent(S.use)}` : "") + point;
    // Con la ruta entera: en la V2, con <base href="/">, «#…» solo apuntaba a la raíz y el enlace abría el panel
    history.replaceState(null, "", location.pathname + location.search + hash);
    updateCoverage();
  }, 400);
}
/** Copia la cámara del motor visible en S (centro, distancia, rumbo e inclinación). */
function saveCamera() {
  const cur = engine();
  if ((cur === E3 && E3.viewer) || (cur === E2 && E2.map)) Object.assign(S, cur.getCamera());
}
const URL_STATE = readUrlState();
if (URL_STATE.lat != null) {
  Object.assign(S, { lat: URL_STATE.lat, lon: URL_STATE.lon, height: zoomToHeight(URL_STATE.zoom, URL_STATE.lat),
    bearing: URL_STATE.bearing, pitch: URL_STATE.pitch });
}
if (URL_STATE.time) Object.assign(S.time, URL_STATE.time);

// ------------------------------------------------------------------ capas (catálogo de la API)
// Los pasos de cada capa con tiempo los da la API (/v1/layers/{id}/frames): horas en las capas
// date/datetime (?time=) y fotogramas con id opaco en las capas por fotogramas, como el radar (?frame=).
async function loadFrames(layer) {
  if (!layer.frames_url) return;
  try { layer.frames = (await api(layer.frames_url.replace(/^\/v1/, ""))).data; }
  catch (e) { layer.frames = layer.frames || []; toast(`${layer.title}: ${e.message}`); }
}
function frameList(layer) {
  const f = layer.frames || [];
  const chosen = S.time[layer.id];
  // una hora compartida por URL siempre aparece (un fotograma con hash caducado, no: ya no existe)
  return chosen && layer.time !== "frames" && !f.some((x) => x.id === chosen) ? [{ id: chosen, time: chosen }, ...f] : f;
}
const currentFrame = (l) => S.time[l.id] || l.frames?.at(-1)?.id || l.default_time;
const frameLabel = (l, f) => (l.time === "date" ? f.id.slice(5) : f.time.slice(11, 16) + " UTC");
function tileUrl(layer) {
  const v = layer.time === "none" ? null : currentFrame(layer);
  return `/v1/tiles/${layer.id}/{z}/{x}/{y}` + (v ? `?${layer.time === "frames" ? "frame" : "time"}=${encodeURIComponent(v)}` : "");
}
// Dentro del mapa base, la de más detalle encima (Esri o PNOA tapan a Blue Marble, no al revés)
const groupRank = (g) => (g === LABELS ? 99 : (GROUP_ORDER.indexOf(g) + 10) % 10);
const orderedLayers = () => [...S.layers].sort((a, b) => groupRank(a.group) - groupRank(b.group)
  || (a.group === "base" ? a.max_zoom - b.max_zoom : 0));
// Prioridad de carga. El navegador solo mantiene 6 conexiones con el servidor, y una capa lenta (las nubes de EUMETSAT
// tardan 5-12 s por tesela nueva) las ocupaba todas y retrasaba la foto base y el relieve, que responden en milisegundos.
// Las capas de encima esperan a que la base esté pintada (o 3,5 s como mucho); encender una a mano la abre al instante.
const GATE = { open: false };
const held = (l) => !GATE.open && l.group !== "base" && l.group !== LABELS && l.group !== "terrain";
function openGate() {
  if (GATE.open) return;
  GATE.open = true;
  const eng = engine();
  if ((eng === E3 && E3.viewer) || (eng === E2 && E2.ready)) eng.applyLayers();
}
setTimeout(openGate, 3500);
const overlayLabel = (k) => OVERLAYS[k]?.label || PLUGIN_OV[k]?.label || k;

// ------------------------------------------------------------------ perfiles del mapa base
const PROFILE_GROUPS = new Set(["base", LABELS]);
const has = (id) => S.layers.some((l) => l.id === id);
// Mosaicos Sentinel-2 por año (EOX): el perfil «Terreno» usa el año elegido (el más reciente por defecto)
const S2_RE = /^base\.s2cloudless/;
const s2Year = (l) => Number(/(\d{4})/.exec(l.title)?.[1]);
const s2Layers = () => S.layers.filter((l) => S2_RE.test(l.id)).sort((a, b) => s2Year(b) - s2Year(a));
const s2Pick = () => s2Layers().find((l) => l.id === store.get("dt.map.s2")) || s2Layers()[0];
const profileBase = (prof) => prof.base.map((id) => (S2_RE.test(id) ? s2Pick()?.id || id : id));
/** El perfil que coincide con las capas base y de nombres encendidas, o null si se eligieron a mano. */
function currentProfile() {
  const canon = (id) => (S2_RE.test(id) ? PROFILES.terreno.base[0] : id);   // cualquier año del mosaico es «Terreno»
  const on = new Set(S.layers.filter((l) => PROFILE_GROUPS.has(l.group) && S.on[l.id]).map((l) => canon(l.id)));
  return Object.keys(PROFILES).find((p) => {
    const want = [...PROFILES[p].base, ...PROFILES[p].labels].filter(has);
    return want.length && want.length === on.size && want.every((id) => on.has(id));
  }) || null;
}
function applyProfile(p) {
  const prof = PROFILES[p];
  const base = profileBase(prof);
  for (const l of S.layers) if (PROFILE_GROUPS.has(l.group)) S.on[l.id] = base.includes(l.id) || prof.labels.includes(l.id);
  store.set("dt.map.on", S.on);
  engine().applyLayers(); updateAttrib(); writeUrlState();
  renderLayerControls();
}
/** Cambia el año del mosaico Sentinel-2 sin tocar el resto de capas. */
function applyYear(id) {
  for (const l of s2Layers()) S.on[l.id] = l.id === id;
  store.set("dt.map.s2", id); store.set("dt.map.on", S.on);
  engine().applyLayers(); updateAttrib(); writeUrlState();
  renderLayerControls();
}
function renderProfiles() {
  const cur = currentProfile();
  document.querySelectorAll("#profileSeg button").forEach((b) => {
    const usable = PROFILES[b.dataset.p].base.some(has);
    b.disabled = !usable;
    b.title = usable ? PROFILES[b.dataset.p].note : "Falta su capa base (addon basemaps)";
    b.classList.toggle("on", b.dataset.p === cur);
    b.setAttribute("aria-pressed", String(b.dataset.p === cur));
  });
  $("profileNote").textContent = cur ? PROFILES[cur].note : "Combinación elegida a mano en «Mapa base».";
  const years = $("yearSeg"), mosaics = s2Layers();
  years.hidden = cur !== "terreno" || mosaics.length < 2;
  years.innerHTML = mosaics.map((l) => `<button data-s2="${esc(l.id)}" class="${S.on[l.id] ? "on" : ""}" aria-pressed="${!!S.on[l.id]}"
    title="${esc(l.title)}">${s2Year(l)}</button>`).join("");
  years.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => applyYear(b.dataset.s2)));
  E2.shade();
}

// ------------------------------------------------------------------ perfiles de uso (tiempo, trenes, aviación…)
// Encienden solo lo que hace falta y apagan el resto (también sus temporizadores y peticiones). Lo que se toque a mano
// después sigue funcionando: el chip activo pasa a «Mi selección» en cuanto lo encendido deja de coincidir con un perfil.
const USE = { list: [] };
const useProfile = () => USE.list.find((p) => p.id === S.use);
const stateIds = () => ({ layers: new Set(S.layers.filter((l) => !PROFILE_GROUPS.has(l.group)).map((l) => l.id)),
  overlays: new Set(Object.keys(S.overlays)), base: new Set(S.layers.filter((l) => PROFILE_GROUPS.has(l.group)).map((l) => l.id)) });
/** Qué perfil describe lo encendido ahora (o null: selección manual) y repinta los chips. */
function syncUse() {
  const { layers, overlays, base } = stateIds();
  const first = [...USE.list].sort((x, y) => (y.id === S.use) - (x.id === S.use));   // ante un empate, el perfil que ya estaba
  S.use = matching(first, layers, overlays, S.on, S.overlays, base);
  store.set("dt.map.use", S.use || "");
  renderUse(layers, overlays);
}
function renderUse(layers, overlays) {
  let seg = $("useSeg");
  if (!seg) {
    const anchor = $("profileSeg")?.previousElementSibling;   // el «Base»
    if (!anchor) return;
    anchor.insertAdjacentHTML("beforebegin", `<h3>Qué quiero ver</h3><div class="seg use-seg" id="useSeg" role="group"
      aria-label="Perfil de uso"></div><small id="useNote"></small>`);
    seg = $("useSeg");
    seg.addEventListener("click", (e) => { const b = e.target.closest("button[data-u]"); if (b) applyUse(b.dataset.u); });
  }
  ({ layers, overlays } = layers ? { layers, overlays } : stateIds());
  const isOn = (p) => (p.keep ? !S.use : p.id === S.use);
  seg.innerHTML = USE.list.filter((p) => usable(p, layers, overlays)).map((p) => `<button data-u="${esc(p.id)}" title="${esc(p.note || "")}"
    class="${isOn(p) ? "on" : ""}" aria-pressed="${isOn(p)}">${esc(p.label)}</button>`).join("");
  $("useNote").textContent = useProfile()?.note || "Selección manual: puedes volver a un perfil cuando quieras.";
  syncQuickBar();
}
/** Pone S.on / S.overlays según el perfil; el mapa base no se toca. «Mi selección» recupera lo que había antes. */
async function applyUse(id) {
  const prof = USE.list.find((p) => p.id === id);
  if (!prof) return;
  if (!S.use) store.set("dt.map.custom", { on: S.on, ov: S.overlays });   // lo manual se guarda para poder volver
  const before = { ...S.overlays };
  if (prof.keep) {
    const c = store.get("dt.map.custom", null);
    if (c) {
      for (const l of S.layers) if (!PROFILE_GROUPS.has(l.group)) S.on[l.id] = !!c.on?.[l.id];
      for (const k of Object.keys(S.overlays)) S.overlays[k] = !!c.ov?.[k];
    }
  } else {
    const wantL = new Set(prof.layers || []), wantO = new Set(prof.overlays || []);
    for (const l of S.layers) if (!PROFILE_GROUPS.has(l.group)) S.on[l.id] = wantL.has(l.id);
    for (const k of Object.keys(S.overlays)) S.overlays[k] = wantO.has(k);
  }
  openGate();
  await Promise.all(S.layers.filter((l) => S.on[l.id] && l.frames_url && !l.frames).map(loadFrames));   // fotogramas bajo demanda
  store.set("dt.map.on", S.on); store.set("dt.map.ov", S.overlays);
  for (const k of Object.keys(S.overlays)) {
    if (S.overlays[k] === !!before[k]) continue;
    if (S.overlays[k]) startOv(k); else stopOv(k);
  }
  if (prof.view) engine().flyTo({ lon: prof.view.lon, lat: prof.view.lat, height: zoomToHeight(prof.view.zoom, prof.view.lat), bearing: 0, pitch: 0 });
  engine().applyLayers(); engine().drawOverlays(Object.keys(S.overlays));
  renderLayerControls(); updateAttrib(); writeUrlState();
  S.use = prof.keep ? null : id;   // «Mi selección» no es un perfil: el siguiente cambio vuelve a calcularlo
  syncUse();
}

// Grupos plegables: abiertos los que tienen algo encendido (salvo la base, que llevan los perfiles), o como se dejaron
const groupOpen = (g, ls) => store.get("dt.map.groups", {})[g] ?? (!PROFILE_GROUPS.has(g) && ls.some((l) => S.on[l.id]));
function renderLayerControls() {
  const groups = {};
  for (const l of orderedLayers()) (groups[l.group] ||= []).push(l);
  $("layerList").innerHTML = Object.entries(groups).map(([g, ls]) => `<details class="mgroup" data-g="${esc(g)}" ${groupOpen(g, ls) ? "open" : ""}>
    <summary>${esc(GROUP_LABEL[g] || g)} <span class="n">${ls.filter((l) => S.on[l.id]).length}/${ls.length}</span></summary>` + ls.map((l) => `
    <div class="lyr"><input type="checkbox" id="ly_${l.id}" data-ly="${l.id}" ${S.on[l.id] ? "checked" : ""}>
      <label for="ly_${l.id}" title="${esc(l.attribution)}">${esc(l.title)}${SPAIN_ONLY.some((p) => l.id.startsWith(p))
        ? ` <small class="cov" data-cov="${l.id}">· solo España</small>` : ""}</label>
      ${l.time !== "none" ? `<select data-time="${l.id}" aria-label="Hora de ${esc(l.title)}">${frameList(l).map((f) =>
        `<option value="${esc(f.id)}" ${f.id === currentFrame(l) ? "selected" : ""}>${esc(frameLabel(l, f))}</option>`).join("")}</select>` : ""}
    </div>`).join("") + "</details>").join("");
  document.querySelectorAll("#layerList details").forEach((d) => d.addEventListener("toggle", () => {
    store.set("dt.map.groups", { ...store.get("dt.map.groups", {}), [d.dataset.g]: d.open });
  }));
  document.querySelectorAll("[data-ly]").forEach((el) => el.addEventListener("change", async () => {
    openGate(); S.on[el.dataset.ly] = el.checked; store.set("dt.map.on", S.on);
    const layer = S.layers.find((l) => l.id === el.dataset.ly);
    if (el.checked && layer?.frames_url && !layer.frames) { await loadFrames(layer); renderLayerControls(); }   // fotogramas al encenderla
    engine().applyLayers(); updateAttrib(); writeUrlState();
    const summary = el.closest("details")?.querySelector(".n");
    if (summary) { const all = el.closest("details").querySelectorAll("[data-ly]"); summary.textContent = `${[...all].filter((x) => x.checked).length}/${all.length}`; }
    renderProfiles(); renderTimeline(); syncUse();
  }));
  document.querySelectorAll("[data-time]").forEach((el) => el.addEventListener("change", () => {
    S.time[el.dataset.time] = el.value; engine().setLayerTime(el.dataset.time); writeUrlState();
  }));
  $("overlayList").innerHTML = Object.keys(S.overlays).map((k) => `<div class="lyr">
    <input type="checkbox" id="ov_${k}" data-ov="${k}" ${S.overlays[k] ? "checked" : ""}><label for="ov_${k}">${esc(overlayLabel(k))}</label></div>
    ${PLUGIN_OV[k]?.controls ? `<div data-ovctl="${k}" style="margin:2px 0 10px 24px" ${S.overlays[k] ? "" : "hidden"}></div>` : ""}`).join("");
  document.querySelectorAll("[data-ov]").forEach((el) => el.addEventListener("change", () => {
    const k = el.dataset.ov;
    S.overlays[k] = el.checked; store.set("dt.map.ov", S.overlays);
    const ctl = document.querySelector(`[data-ovctl="${k}"]`);
    if (ctl) ctl.hidden = !el.checked;
    if (el.checked) startOv(k); else stopOv(k);
    engine().drawOverlays([k]); updateAttrib(); writeUrlState(); syncUse();
    $("ovCount").textContent = `${Object.values(S.overlays).filter(Boolean).length}/${Object.keys(S.overlays).length}`;
  }));
  document.querySelectorAll("[data-ovctl]").forEach(renderOverlayControls);
  $("ovCount").textContent = `${Object.values(S.overlays).filter(Boolean).length}/${Object.keys(S.overlays).length}`;
  renderProfiles();
  renderTimeline();
}
/** Controles propios de una capa (webApi 1, aditivo): `controls(el, ctx)`; `ctx.refresh()` recarga y redibuja. */
function renderOverlayControls(el) {
  const k = el.dataset.ovctl, o = PLUGIN_OV[k];
  try { o.controls(el, { ...pluginCtx(), refresh: () => loadPluginOverlay(k) }); }
  catch (e) { el.textContent = `${o.label}: ${e.message}`; }
}
function updateAttrib() {
  const on = S.layers.filter((l) => S.on[l.id] && (S.view === "3d" || (l.group !== LABELS && l.id !== VECTOR_2D))).map((l) => l.attribution);
  const extra = S.view === "2d" ? ["OpenFreeMap © OpenStreetMap"] : [];
  // la atribución de una capa puede depender de sus datos (p. ej. el modelo elegido): función opcional
  const credit = (k, o) => { try { return typeof o.attribution === "function" ? o.attribution(S.data[k]) : o.attribution; } catch { return null; } };
  const plugins = Object.entries(PLUGIN_OV).filter(([k]) => S.overlays[k]).map(([k, o]) => credit(k, o)).filter(Boolean);
  const detail = detailVisible() ? [S.layers.find((l) => l.id === DETAIL.id).attribution] : [];
  $("attrib").textContent = [...new Set([...on, ...detail, ...extra, "Open-Meteo", "USGS/EMSC", ...plugins])].join(" · ");
}
/** ¿Se está viendo la ortofoto del detalle? (cerca y dentro de su cobertura) */
function detailVisible() {
  const eng = engine();
  if (!detailOn() || !eng.zoom || !((eng === E3 && E3.viewer) || (eng === E2 && E2.ready))) return false;
  const box = eng.viewBox();
  return eng.zoom() >= DETAIL.from && !!box && inSpain(box);
}
/** Cobertura a la vista: las capas que solo cubren España avisan si la vista cae fuera, y el detalle dice qué se ve. */
function updateCoverage() {
  const eng = engine(), ready = (eng === E3 && E3.viewer) || (eng === E2 && E2.ready);
  const box = ready ? eng.viewBox() : null, outside = !!box && !inSpain(box);
  document.querySelectorAll("[data-cov]").forEach((el) => {
    el.textContent = outside ? "· solo España (fuera de la vista)" : "· solo España";
    el.classList.toggle("off", outside);
  });
  const note = $("detailNote");
  if (note) {
    note.textContent = !store.get("dt.map.detail", true) ? "" : !detailOn()
      ? "Solo con la foto de Esri (perfil «Satélite») y sin la ortofoto completa encendida."
      : !ready || eng.zoom() < DETAIL.from ? "De cerca (desde z15) en España: ortofoto PNOA del IGN, 25 cm por píxel."
        : outside ? "Fuera de España: foto de Esri (Vantor y otros)." : "Viendo la ortofoto PNOA del IGN (25 cm por píxel) donde la hay.";
  }
  updateAttrib();
  updateImageryNote();
}
/** Fecha de la foto del mapa base a la vista, arriba a la derecha. Esri mezcla fotos de años distintos: su fecha sale de
 *  la capa de metadatos (ruta del plugin basemaps, porque la CSP no deja al navegador pedírsela); el mosaico Sentinel-2
 *  es de un año y la ortofoto PNOA no publica la fecha de cada vuelo. En amarillo si la foto tiene más de 2 años. */
const IMG_NOTE = { seq: 0, key: "", cache: new Map() };
const fmtDay = (iso) => fmtTime(`${iso}T12:00:00Z`, undefined, { day: "numeric", month: "short", year: "numeric" });
function setImageryNote(text, old = false) {
  const el = $("imageryNote");
  if (!el) return;
  el.hidden = !text; el.textContent = text || ""; el.classList.toggle("old", !!text && old);
}
async function updateImageryNote() {
  const eng = engine();
  if (!((eng === E3 && E3.viewer) || (eng === E2 && E2.ready))) return;
  const base = orderedLayers().filter((l) => l.group === "base" && S.on[l.id] && !(S.view === "2d" && l.id === VECTOR_2D)).at(-1);
  const top = detailVisible() ? S.layers.find((l) => l.id === DETAIL.id) : base;
  if (!top) return setImageryNote("");
  if (top.id === DETAIL.id || top.id === "base.pnoa") return setImageryNote("Ortofoto PNOA (IGN): el servicio no indica la fecha de cada vuelo");
  const year = /(?:^|\D)(20\d\d)(?:\D|$)/.exec(top.title)?.[1];
  if (year) return setImageryNote(`Mosaico Sentinel-2 de ${year} · 10 m por píxel`, Number(year) < new Date().getFullYear() - 1);
  if (top.id !== "base.esri") return setImageryNote("");
  const c = S.lat != null ? { lat: S.lat, lon: S.lon } : null, level = Math.floor(eng.zoom()) + 1;
  if (!c) return;
  const key = `${c.lat.toFixed(2)},${c.lon.toFixed(2)},${level}`;
  if (key === IMG_NOTE.key && !$("imageryNote").hidden) return;
  IMG_NOTE.key = key;
  const seq = ++IMG_NOTE.seq;
  let img = IMG_NOTE.cache.get(key);
  if (img === undefined) {
    try { img = (await api(`/x/basemaps/fecha${qs({ lat: c.lat.toFixed(4), lon: c.lon.toFixed(4), level })}`)).data.image; }
    catch { img = undefined; }
    if (seq !== IMG_NOTE.seq) return;               // el mapa se movió mientras tanto
    if (img !== undefined) IMG_NOTE.cache.set(key, img);
  }
  if (!img) return setImageryNote(img === null ? "Esri: sin datos de la foto en este punto" : "");
  if (!img.date) return setImageryNote(`Esri · ${img.source || "mosaico"} (baja resolución, sin fecha)`);
  const res = img.resolution_m != null ? ` · ${img.resolution_m >= 1 ? `${img.resolution_m} m` : `${Math.round(img.resolution_m * 100)} cm`} por píxel` : "";
  setImageryNote(`Foto del ${fmtDay(img.date)} · ${img.source || "Esri"}${res}`, Date.now() - Date.parse(img.date) > 2 * 365 * 86400e3);
}

// ------------------------------------------------------------------ datos del core
async function loadData() {
  const weekAgo = new Date(Date.now() - 7 * 86400e3).toISOString();
  const monthAgo = new Date(Date.now() - 30 * 86400e3).toISOString();
  const [locs, quakes, events] = await Promise.allSettled([
    api("/locations"),
    api(`/events${qs({ types: "earthquake", from: weekAgo, limit: 3000 })}`),
    api(`/events${qs({ types: "fire,tropical_cyclone,storm,volcano,flood,drought,dust", from: monthAgo, limit: 3000 })}`),
  ]);
  if (locs.status === "fulfilled") S.data.locations = locs.value.data;
  if (quakes.status === "fulfilled") S.data.quakes = quakes.value.features.filter((f) => f.geometry?.type === "Point");
  if (events.status === "fulfilled") S.data.events = events.value.features.filter((f) => f.geometry?.type === "Point");
  engine().drawOverlays(["locations", "quakes", "events", "regions"]);
  updateStatus();
}
function updateStatus() {
  const parts = Object.entries(PLUGIN_OV).filter(([k, o]) => S.overlays[k] && o.status)
    .map(([k, o]) => { try { return o.status(S.data[k] || []); } catch { return null; } }).filter(Boolean);
  status([...parts, `${S.data.quakes.length} terremotos`, `${S.data.events.length} eventos`].join(" · "));
}

// ------------------------------------------------------------------ capas de los plugins
const ui = {
  show: (html) => { $("infoBody").innerHTML = html; },
  set: (id, html) => { const el = document.getElementById(id); if (el) el.innerHTML = html; },
  drawTrail: (trail) => engine().drawTrail(trail),
};
const pluginCtx = () => ({ ...helpers, ui, satellite: window.satellite });
const timers = {};
async function loadPluginOverlay(k) {
  const o = PLUGIN_OV[k];
  try {
    S.data[k] = await o.load(pluginCtx());
    if (S.overlays[k]) engine().drawOverlays([k]);
    updateStatus(); updateAttrib();
    // La ficha de un punto sigue a la hora: el valor de las capas se rehace sin perder la selección
    if (S.sel?.kind === "point" && $("probeBox")) $("probeBox").innerHTML = probes(S.sel.lat, S.sel.lon);
    renderTimeChip();
    const ctl = document.querySelector(`[data-ovctl="${k}"]`);
    if (ctl && !ctl.contains(document.activeElement)) renderOverlayControls(ctl);   // sin quitar el foco del control
    // La barra común sigue al paso del plugin si se movió desde sus propios controles
    if (o.times && !T.timer && !T.pending) {
      try { const at = o.time?.(S.data[k]); if (at) T.at = at; } catch { /* sin hora */ }
      renderTimeline();
    }
  } catch (e) { status(`${o.label}: ${e.message}`); }
}
// Lo apagado no consume: la carga y el temporizador de una capa de plugin existen solo mientras está encendida, y no se
// refresca con la pestaña oculta (al volver se recarga una vez).
function startOv(k) {
  const o = PLUGIN_OV[k];
  if (!o) return;
  loadPluginOverlay(k);
  if (o.refreshMs && !timers[k]) timers[k] = setInterval(() => { if (S.overlays[k] && !document.hidden) loadPluginOverlay(k); }, o.refreshMs);
}
function stopOv(k) { clearInterval(timers[k]); delete timers[k]; }
function schedulePluginOverlays() {
  for (const k of Object.keys(PLUGIN_OV)) if (S.overlays[k]) startOv(k);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) for (const k of Object.keys(timers)) if (S.overlays[k]) loadPluginOverlay(k);
  });
}
const iconCache = {};
function icon(name) {
  if (!(name in iconCache)) {
    try { iconCache[name] = registry.icons[name]?.() || null; } catch { iconCache[name] = null; }
  }
  return iconCache[name];
}
/** Icono de un evento con la forma de su tipo (círculo, triángulo, rombo o cuadrado) y su color, con borde oscuro. */
function eventIcon(type) {
  const key = `ev-${EVENT_COLOR[type] ? type : "other"}`;
  if (!(key in iconCache)) {
    const c = document.createElement("canvas"), g = c.getContext("2d"), s = 20, r = 7;
    c.width = c.height = s;
    g.beginPath();
    const shape = EVENT_SHAPE[type] || "circle";
    if (shape === "triangle") { g.moveTo(10, 2.5); g.lineTo(17.5, 16); g.lineTo(2.5, 16); g.closePath(); }
    else if (shape === "diamond") { g.moveTo(10, 2); g.lineTo(18, 10); g.lineTo(10, 18); g.lineTo(2, 10); g.closePath(); }
    else if (shape === "square") g.rect(4, 4, 12, 12);
    else g.arc(10, 10, r, 0, 2 * Math.PI);
    g.fillStyle = EVENT_COLOR[type] || EVENT_COLOR.other; g.globalAlpha = 0.9; g.fill();
    g.globalAlpha = 1; g.lineWidth = 1.5; g.strokeStyle = "#000000b0"; g.stroke();
    iconCache[key] = c;
  }
  return { key, canvas: iconCache[key] };
}
// Etiquetas por zoom en el 2D: cada marca trae el zoom mínimo de su nombre (`lz`). MapLibre solo acepta el zoom en un
// `step` de primer nivel, así que se escalona en tramos fijos
const LABEL_STEPS = [5, 7, 9, 11, 13];
const labelByZoom = ["step", ["zoom"], "", ...LABEL_STEPS.flatMap((z) =>
  [z, ["case", ["<=", ["coalesce", ["get", "lz"], 99], z], ["coalesce", ["get", "label"], ""], ""]])];
/** Zoom desde el que se lee el nombre de una marca: el equivalente de su distancia máxima en 3D. */
const labelZoom = (m, fallback) => heightToZoom(m.labelMaxDistance || fallback, m.lat || 0);
// Marcas fijas sin id (cámaras, estaciones, avisos): se agrupan de lejos. Las de id (aviones, satélites) nunca
const groupable = (m) => m.id == null && !m.icon;
function marksOf(k) {
  const o = PLUGIN_OV[k];
  if (!o.mark || !Array.isArray(S.data[k])) return [];        // capas solo de imagen (raster): sin marcas
  return S.data[k].map((item) => {
    try { const m = o.mark(item); return m && Number.isFinite(m.lon) && Number.isFinite(m.lat) ? { m, item } : null; }
    catch { return null; }
  }).filter(Boolean);
}
// Formas opcionales de una capa (webApi 1, aditivo): polígonos y líneas, p. ej. el cono de un ciclón
function shapesOf(k) {
  const o = PLUGIN_OV[k];
  if (!o.shapes) return [];
  try {
    return (o.shapes(S.data[k] || []) || []).filter((sh) => ["polygon", "line"].includes(sh?.type) && Array.isArray(sh.coords)
      && sh.coords.length >= (sh.type === "polygon" ? 3 : 2) && sh.coords.every((c) => Number.isFinite(c[0]) && Number.isFinite(c[1])));
  } catch { return []; }
}
// Imagen georreferenciada de una capa (webApi 1, aditivo): mallas de predicción. El plugin da el `bbox` (bordes) y
// el color de cada punto (`sample(lon, lat)` → [r, g, b, a] o null), y el shell la convierte en teselas Mercator de
// 256 px que pinta él mismo: un protocolo propio en MapLibre y `requestImage` en Cesium. Cada tesela se calcula a
// su zoom (nítida de cerca) y ninguna se recorta: una fuente `canvas` de MapLibre 5.0 en globo solo se veía dentro
// de una tesela. Con `key`, las teselas ya hechas se reutilizan al animar.
const RASTERS = new Map();      // id de imagen -> definición del plugin (las últimas)
const TILES = new Map();        // "id/z/x/y" -> canvas
let rasterSeq = 0;
function rasterOf(k) {
  const o = PLUGIN_OV[k];
  if (!o?.raster || !S.overlays[k] || !S.data[k]) return null;
  try {
    const r = o.raster(S.data[k]);
    if (!r || !Array.isArray(r.bbox) || r.bbox.length !== 4 || !r.bbox.every(Number.isFinite) || typeof r.sample !== "function") return null;
    r.id = r.key != null ? String(r.key) : `r${++rasterSeq}`;
    RASTERS.set(r.id, r);
    if (RASTERS.size > 8) RASTERS.delete(RASTERS.keys().next().value);
    return r;
  } catch { return null; }
}
const tileLat = (y, z) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / 2 ** z))) * 180 / Math.PI;
/** Tesela XYZ (Web Mercator) de una imagen, o null si no la toca. */
function rasterTile(r, z, x, y) {
  const ck = `${r.id}/${z}/${x}/${y}`;
  if (TILES.has(ck)) return TILES.get(ck);
  const [w, s, e, n] = r.bbox, west = x / 2 ** z * 360 - 180, east = (x + 1) / 2 ** z * 360 - 180;
  const north = tileLat(y, z), south = tileLat(y + 1, z);
  let c = null;
  if (east > w && west < e && north > s && south < n) {
    c = document.createElement("canvas");
    c.width = c.height = 256;
    const g = c.getContext("2d"), img = g.createImageData(256, 256), px = img.data;
    for (let py = 0; py < 256; py++) {
      const lat = tileLat(y + (py + 0.5) / 256, z);
      if (lat < s || lat > n) continue;
      for (let pxx = 0; pxx < 256; pxx++) {
        const lon = west + (pxx + 0.5) / 256 * (east - west);
        if (lon < w || lon > e) continue;
        const rgba = r.sample(lon, lat);
        if (!rgba) continue;
        const i = (py * 256 + pxx) * 4;
        px[i] = rgba[0]; px[i + 1] = rgba[1]; px[i + 2] = rgba[2]; px[i + 3] = rgba[3] ?? 255;
      }
    }
    g.putImageData(img, 0, 0);
  }
  TILES.set(ck, c);
  if (TILES.size > 600) TILES.delete(TILES.keys().next().value);
  return c;
}
// Fundido entre pasos de una imagen; sin él si el sistema pide menos movimiento
const FADE_MS = 350;
const fadeMs = () => (REDUCED() ? 0 : FADE_MS);
let emptyTile = null;
const blank = () => { if (!emptyTile) { emptyTile = document.createElement("canvas"); emptyTile.width = emptyTile.height = 256; } return emptyTile; };
// Viento animado (webApi 1, aditivo): `flow(data)` → { key, bbox: [oeste, sur, este, norte] de los centros, nx, ny,
// u, v } con las componentes en m/s de norte a sur (NaN = sin dato). El shell lo anima con partículas en la GPU
// (js/wind.js): en 2D, una capa propia de MapLibre; en 3D, un lienzo encima de Cesium que se dibuja con su cámara.
function flowOf(k) {
  const o = PLUGIN_OV[k];
  if (!o?.flow || !S.overlays[k] || !S.data[k]) return null;
  try {
    const f = o.flow(S.data[k]);
    const ok = f && Array.isArray(f.bbox) && f.bbox.length === 4 && f.bbox.every(Number.isFinite) && f.nx >= 2 && f.ny >= 2
      && f.u?.length === f.nx * f.ny && f.v?.length === f.nx * f.ny;
    return ok ? f : null;
  } catch { return null; }
}
// Velocidad de las partículas en pantalla: a 10 m/s avanzan ~1 px por fotograma a 60 fps, y su cola mide ~12 px
const WIND_STEP = 0.1, WIND_TAIL = 1.2;
const windCount = () => Math.ceil(Math.sqrt(qualityNow().wind)) ** 2;     // el estado es una textura cuadrada
const WIND = { stamps: [], warned: false };      // horas de los últimos fotogramas dibujados (para medir los fps)
function windFrame() {
  const now = performance.now();
  WIND.stamps.push(now);
  while (WIND.stamps.length && now - WIND.stamps[0] > 3000) WIND.stamps.shift();
}
function windUnavailable() {
  if (WIND.warned) return;
  WIND.warned = true;
  toast("Viento animado: este navegador no puede usar texturas float de WebGL2 (se ve el resto de la capa)");
}
/** Valor de las capas activas en un punto (webApi 1, aditivo: `probe(lat, lon, data)` → [{label, value}]). */
function probes(lat, lon) {
  const rows = [];
  for (const [k, o] of Object.entries(PLUGIN_OV)) {
    if (!o.probe || !S.overlays[k] || !S.data[k]) continue;
    try { for (const p of o.probe(lat, lon, S.data[k]) || []) rows.push(`<dt>${esc(p.label)}</dt><dd>${esc(p.value)}</dd>`); }
    catch { /* sin valor en ese punto */ }
  }
  return rows.length ? `<dl class="kv">${rows.join("")}</dl>` : "";
}
// Marcas que se mueven (webApi 1, aditivo): con `id`, `speed_ms` y `rotation` (rumbo) se extrapolan entre
// lecturas, como hace God's Eye View con los aviones (dead reckoning). Sin esos campos, la marca no se mueve.
const moving = (m) => m.id != null && m.speed_ms > 0 && Number.isFinite(m.rotation);
// Capas de datos de poca resolución (nubes, radar, mar): de cerca son un borrón que tapa la calle, así que se
// atenúan con el zoom (a z12 el 60 % de su opacidad; a z15, el 30 %). Igual en los dos motores.
const lowRes = (l) => l.group !== "base" && l.group !== LABELS && l.max_zoom <= 9;
const FADE = [[12, 0.6], [15, 0.3]];
function fadeAt(l, zoom) {
  const stops = [[l.max_zoom + 1, 1], ...FADE];
  if (zoom <= stops[0][0]) return 1;
  for (let i = 1; i < stops.length; i++) {
    const [z0, f0] = stops[i - 1], [z1, f1] = stops[i];
    if (zoom <= z1) return f0 + (f1 - f0) * (zoom - z0) / (z1 - z0);
  }
  return FADE.at(-1)[1];
}
const horizonS = (k) => ((PLUGIN_OV[k]?.refreshMs || 30000) / 1000) * 1.5;   // nunca más allá de 1,5 recargas
/** Punto a `dist` metros con rumbo `headingDeg` (gran círculo). */
function advance(lon, lat, headingDeg, dist) {
  const R = 6371008.8, d = dist / R, h = headingDeg * Math.PI / 180, p1 = lat * Math.PI / 180, l1 = lon * Math.PI / 180;
  const p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(h));
  const l2 = l1 + Math.atan2(Math.sin(h) * Math.sin(d) * Math.cos(p1), Math.cos(d) - Math.sin(p1) * Math.sin(p2));
  return [((l2 * 180 / Math.PI + 540) % 360) - 180, p2 * 180 / Math.PI];
}

// ------------------------------------------------------------------ selección y panel de detalle
// Lo elegido se marca con un anillo y su nombre, encima de todo y sin competir con otras etiquetas. Las marcas que se
// mueven (aviones) se siguen por su id. La ficha se abre al elegir algo (abajo en el móvil) y se cierra con ✕ o Esc.
const INFO_HINT = "Haz clic en el mapa, un avión, un terremoto o un satélite.";
function select(sel) {
  S.sel = sel;
  $("info").classList.remove("empty");
  document.body.classList.add("info-open");
  engine().drawSelection?.();
  engine().reveal?.(sel);
  writeUrlState();
}
function relabel(label) {
  if (!S.sel) return;
  S.sel.label = label;
  engine().drawSelection?.();
}
function clearSelection() {
  S.sel = null;
  $("info").classList.add("empty");
  document.body.classList.remove("info-open");
  $("infoBody").innerHTML = INFO_HINT;
  for (const eng of [E3, E2]) eng.drawSelection?.();
  writeUrlState();
}
async function showPoint(lat, lon) {
  const layerValues = probes(lat, lon);
  select({ kind: "point", lon, lat, label: null });
  const sel = S.sel;
  $("infoBody").innerHTML = `<div id="probeBox">${layerValues}</div><span class="muted">Consultando ${lat.toFixed(3)}, ${lon.toFixed(3)}…</span>`;
  try {
    const d = (await api(`/x/open-meteo/current${qs({ lat: lat.toFixed(4), lon: lon.toFixed(4) })}`)).data;
    if (S.sel !== sel) return;              // mientras tanto se eligió otra cosa
    const v = (k) => d.values[k]?.value;
    if (v("temperature_2m") != null) relabel(`${Math.round(v("temperature_2m"))} °C`);
    $("infoBody").innerHTML = `<div style="font-size:26px;font-weight:650">${v("temperature_2m")} °C</div>
      <div>${esc(helpers.WMO[v("weather_code")] ?? "")} · sensación ${v("apparent_temperature")} °C</div>
      <dl class="kv"><dt>Viento</dt><dd>${(v("wind_speed_10m") * 3.6).toFixed(0)} km/h ${helpers.compass(v("wind_direction_10m"))}</dd>
      <dt>Rachas</dt><dd>${(v("wind_gusts_10m") * 3.6).toFixed(0)} km/h</dd><dt>Humedad</dt><dd>${v("relative_humidity_2m")} %</dd>
      <dt>Nubes</dt><dd>${v("cloud_cover")} %</dd><dt>Lluvia</dt><dd>${v("precipitation")} mm</dd><dt>Presión</dt><dd>${v("pressure_msl")} hPa</dd></dl>
      <small>${lat.toFixed(3)}, ${lon.toFixed(3)} · modelo ${esc(d.observed_at.slice(11, 16))} UTC</small><div id="probeBox">${probes(lat, lon)}</div>
      <p><button id="savePt">Guardar como ubicación</button></p>`;
    $("savePt").onclick = async () => {
      const name = prompt("Nombre de la ubicación", `Punto ${lat.toFixed(2)}, ${lon.toFixed(2)}`);
      if (!name) return;
      await api("/locations", { method: "POST", body: JSON.stringify({ name, lat, lon }) });
      toast("Guardada. Se descarga su previsión y su histórico desde 1940.");
      loadData();
    };
  } catch (e) { if (S.sel === sel) $("infoBody").innerHTML = `<div id="probeBox">${probes(lat, lon)}</div><span class="muted">Sin datos: ${esc(e.message)}</span>`; }
}
function showEvent(p) {
  $("infoBody").innerHTML = `<span class="pill">${esc(p.type)}</span> <b>${esc(p.title || p.external_id)}</b>
    <dl class="kv"><dt>Fecha</dt><dd>${fmtTime(p.started_at, undefined, { dateStyle: "medium", timeStyle: "short" })}</dd>
    ${p.magnitude != null ? `<dt>Magnitud</dt><dd>${p.magnitude} ${esc(p.magnitude_unit || "")}</dd>` : ""}
    ${p.depth_km != null ? `<dt>Profundidad</dt><dd>${p.depth_km} km</dd>` : ""}
    <dt>Fuente</dt><dd>${esc(p.source)}</dd></dl>${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">Ficha oficial</a>` : ""}`;
}
/** Un objeto del mapa elegido en (lon, lat): se marca y se abre su ficha. */
function pick(dt, lon, lat) {
  if (dt.kind === "location") {
    showPoint(dt.data.lat, dt.data.lon);
    return relabel(dt.data.name);
  }
  if (dt.kind === "event") {
    const p = dt.data;
    select({ kind: "event", lon, lat, label: p.magnitude != null ? `M${p.magnitude}` : p.title || null });
    return showEvent(p);
  }
  if (dt.kind === "plugin") {
    const o = PLUGIN_OV[dt.overlay];
    let m = null;
    try { m = o.mark?.(dt.data); } catch { /* sin marca */ }
    select({ kind: "plugin", overlay: dt.overlay, id: m?.id ?? null, lon: m?.lon ?? lon, lat: m?.lat ?? lat, alt: m?.alt_m || 0,
      label: m?.label || null });
    try { return o?.pick?.(dt.data, pluginCtx()); } catch (e) { toast(`${o.label}: ${e.message}`); }
  }
}

// ------------------------------------------------------------------ motor 3D (Cesium)
const SHADERS = {
  nvg: `uniform sampler2D colorTexture; in vec2 v_textureCoordinates;
    float rnd(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233))) * 43758.5453); }
    void main(){ vec3 c = texture(colorTexture, v_textureCoordinates).rgb; float l = dot(c, vec3(.299,.587,.114));
      l = pow(l, .7) * 1.6 + (rnd(v_textureCoordinates * czm_frameNumber) - .5) * .12;
      float v = smoothstep(.85, .35, distance(v_textureCoordinates, vec2(.5))); out_FragColor = vec4(vec3(.15, 1., .25) * l * v, 1.); }`,
  flir: `uniform sampler2D colorTexture; in vec2 v_textureCoordinates;
    vec3 ironbow(float t){ return clamp(vec3(1.5*t, 2.*t - .6, 4.*t*(1.-t) - .2 + max(t-.8, 0.)*5.), 0., 1.); }
    void main(){ float l = dot(texture(colorTexture, v_textureCoordinates).rgb, vec3(.299,.587,.114)); out_FragColor = vec4(ironbow(l), 1.); }`,
  crt: `uniform sampler2D colorTexture; in vec2 v_textureCoordinates;
    void main(){ vec2 uv = v_textureCoordinates; vec2 d = uv - .5; uv = .5 + d * (1. + .08 * dot(d, d));
      vec3 c = texture(colorTexture, uv).rgb; float s = .85 + .15 * sin(uv.y * czm_viewport.w * 3.1416);
      out_FragColor = vec4(c * s * smoothstep(.9, .4, length(d)), 1.); }`,
};

const NIGHT_LAYERS = new Set(["gibs.night", "gibs.blackmarble"]);
// De lejos, sismos y eventos se agrupan en una burbuja con su número (color de la capa)
const CLUSTER_COLOR = { quakes: "#ff8c42", events: "#bf5af2" };
const PLUGIN_CLUSTER = "#5e8fa3";

const E3 = {
  viewer: null, imagery: {}, ds: {}, stage: null, tiles: null, detail: [],
  urls: {},            // capa -> URL de teselas que lleva (al volver del 2D no se recarga si no cambió la hora)
  leaving: {},         // capa -> capas de imágenes que salen en un fundido de hora
  mix: {},             // capa -> 0..1 del fundido en curso (1 = solo la nueva)
  rasters: {},         // overlay -> { id, layer }: imagen de un plugin (mallas) como capa de imágenes
  live: {},            // overlay -> Map(id -> entidad): las marcas con id se mueven en lugar de recrearse
  movingCount: {},     // overlay -> marcas que se extrapolan ahora
  holds: new Set(),    // quién necesita un fotograma continuo; sin nadie, solo se dibuja cuando algo cambia
  init() {
    const v = this.viewer = new Cesium.Viewer("view3d", { baseLayer: false, baseLayerPicker: false, geocoder: false,
      homeButton: false, sceneModePicker: false, navigationHelpButton: false, animation: false, timeline: false,
      fullscreenButton: false, infoBox: false, selectionIndicator: false,
      msaaSamples: 4, useBrowserRecommendedResolution: false });
    v.scene.globe.baseColor = Cesium.Color.fromCssColorString("#0b1a2a");
    // Si WebGL falla a mitad (contexto perdido, memoria), el 2D sigue en vez de quedarse una pantalla muerta
    v.scene.renderError.addEventListener((_scene, err) => { console.error(err); fallback2d("el globo 3D dejó de dibujarse"); });
    this.quality(v);
    this.pinchZoom(v);
    for (const l of orderedLayers()) { this.imagery[l.id] = this.makeLayer(l); this.urls[l.id] = tileUrl(l); }
    this.makeDetail();
    // Cámara: ni bajo el suelo ni más allá de donde el globo cabe en la pantalla
    Object.assign(v.scene.screenSpaceCameraController, { minimumZoomDistance: 30, maximumZoomDistance: 4e7 });
    this.keyboard(v);
    for (const k of [...Object.keys(S.overlays), "trail", "sel"]) this.dataSource(k);
    for (const k of Object.keys(CLUSTER_COLOR)) this.cluster(k, CLUSTER_COLOR[k]);
    for (const k of Object.keys(PLUGIN_OV)) this.cluster(k, PLUGIN_CLUSTER);      // sus marcas fijas sin id
    this.setCamera();
    v.camera.moveStart.addEventListener(() => { this.moving = true; });
    v.camera.moveEnd.addEventListener(() => { this.moving = false; writeUrlState(); });
    setTimeout(updateImageryNote, 800);
    // Las capas de encima entran cuando la base y el relieve ya están cargados
    const t3 = performance.now();
    const stopGate = v.scene.globe.tileLoadProgressEvent.addEventListener(() => {
      if (v.scene.globe.tilesLoaded && performance.now() - t3 >= 400) { stopGate(); openGate(); }
    });
    v.camera.percentageChanged = 0.05;
    v.camera.changed.addEventListener(() => { this.fade(); needle(Cesium.Math.toDegrees(v.camera.heading)); });
    const deg = Cesium.Math.toDegrees;
    new Cesium.ScreenSpaceEventHandler(v.scene.canvas).setInputAction((e) => {
      // El anillo de la selección no tapa lo que hay debajo
      const picked = v.scene.drillPick(e.position, 4).find((p) => !this.ds.sel.entities.contains(p.id));
      if (Array.isArray(picked?.id)) return v.flyTo(picked.id, { duration: REDUCED() ? 0 : 1 });    // un grupo: acercarse
      if (picked?.id?.dt) {
        const c = picked.id.position?.getValue(v.clock.currentTime), g = c && Cesium.Cartographic.fromCartesian(c);
        return pick(picked.id.dt, g ? deg(g.longitude) : null, g ? deg(g.latitude) : null);
      }
      const c = v.camera.pickEllipsoid(e.position, v.scene.globe.ellipsoid);
      if (c) { const g = Cesium.Cartographic.fromCartesian(c); showPoint(deg(g.latitude), deg(g.longitude)); }
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK);
    this.applyLayers(); this.drawOverlays(); this.drawSelection();
  },
  render() { this.viewer?.scene.requestRender(); },
  /** Dibujado bajo demanda (el "render governor" de God's Eye View): continuo solo mientras alguien lo pida. */
  hold(id, on) {
    if (on) this.holds.add(id); else this.holds.delete(id);
    if (!this.viewer) return;
    this.viewer.scene.requestRenderMode = this.holds.size === 0;
    // los aviones se deslizan bien a 30 fps; el filtro NVG (ruido animado) usa los de la pantalla
    this.viewer.targetFrameRate = this.holds.size && [...this.holds].every((h) => h === "motion" || h === "wind") ? 30 : undefined;
    this.render();
  },
  /** Nitidez, luz solar real y atmósfera. Sin red: solo ajustes de Cesium. */
  quality(v) {
    const scene = v.scene, globe = scene.globe;
    const pref = pref3d();    // Ajustes → Apariencia (por dispositivo)
    this.applyQuality();
    // Relieve Terrarium (addon terrain) por el proxy del core; sin el addon, el globo liso de siempre
    const terrain = S.terrain?.[0];
    if (terrain && pref.terrain) {
      v.terrainProvider = makeTerrariumProvider(terrain.id);
      scene.verticalExaggeration = Number(pref.exaggeration) || 1;
      globe.depthTestAgainstTerrain = false;     // las marcas (aviones, avisos) siguen visibles sobre el relieve
    }
    globe.tileCacheSize = 300;
    // Sol en su posición real: día y noche, atmósfera que se tiñe al atardecer
    v.clock.currentTime = Cesium.JulianDate.now();
    v.clock.shouldAnimate = true;
    globe.enableLighting = true;
    globe.dynamicAtmosphereLighting = true;
    globe.dynamicAtmosphereLightingFromSun = true;
    scene.skyAtmosphere.show = true;
    scene.skyAtmosphere.saturationShift = -0.12;    // cielo algo más sobrio, como God's Eye View
    scene.skyAtmosphere.brightnessShift = -0.08;
    scene.fog.enabled = true;
    // Bajo demanda: con el mapa quieto no se dibuja nada. El sol avanza, pero un fotograma por minuto basta
    scene.requestRenderMode = true;
    scene.maximumRenderTimeChange = 60;
    // En reposo no hay fotogramas que medir; al moverse o al animar, sí
    const meter = frameMeter();
    scene.postRender.addEventListener(() => meter(S.view === "3d" && (this.holds.size > 0 || this.moving)));
  },
  /** Perfil de calidad en marcha: resolución, antialiasing (MSAA, o FXAA en Ahorro: los dos a la vez solo
   *  emborronan), finura de las teselas (1,5 más finas pero muchas más), atmósfera del suelo y partículas. */
  applyQuality() {
    const v = this.viewer;
    if (!v) return;
    const q = qualityNow(), scene = v.scene;
    v.resolutionScale = Math.min(window.devicePixelRatio || 1, q.res);
    scene.msaaSamples = q.msaa;
    scene.postProcessStages.fxaa.enabled = q.msaa === 1;
    scene.globe.maximumScreenSpaceError = q.sse;
    scene.globe.showGroundAtmosphere = q.groundAtm;
    if (this.wind && this.wind.count !== windCount()) { const k = this.flowOwner; this.windOff(); if (k) this.drawFlow(k); }
    this.render();
  },
  /** Detalle de cerca: la ortofoto PNOA en España como capas de imágenes recortadas, justo encima de la base. */
  makeDetail() {
    const l = S.layers.find((x) => x.id === DETAIL.id);
    if (!l) return;
    const layers = this.viewer.imageryLayers;
    const above = Math.max(...S.layers.filter((x) => x.group === "base").map((x) => layers.indexOf(this.imagery[x.id])));
    this.detail = DETAIL.boxes.map((box, i) => {
      const layer = layers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({ url: tileUrl(l), maximumLevel: l.max_zoom,
        rectangle: Cesium.Rectangle.fromDegrees(...box), credit: l.attribution }), above + 1 + i);
      layer.saturation = 0.95; layer.contrast = 1.05; layer.alpha = 0; layer.show = false;
      return layer;
    });
  },
  /** Pellizco del trackpad (Ctrl+rueda en píxeles) más ágil, como God's Eye View: ×8, con tope de 120. */
  pinchZoom(v) {
    const c = v.scene.screenSpaceCameraController, canvas = v.scene.canvas, own = new WeakSet();
    c.zoomEventTypes = [...c.zoomEventTypes, { eventType: Cesium.CameraEventType.WHEEL, modifier: Cesium.KeyboardEventModifier.CTRL }];
    canvas.addEventListener("wheel", (e) => {
      if (!e.ctrlKey || e.deltaMode !== 0 || own.has(e)) return;
      e.preventDefault(); e.stopImmediatePropagation();
      const ev = new WheelEvent("wheel", { deltaY: Math.max(-120, Math.min(120, e.deltaY * 8)), deltaMode: 0, ctrlKey: true,
        clientX: e.clientX, clientY: e.clientY, bubbles: true, cancelable: true });
      own.add(ev); canvas.dispatchEvent(ev);
    }, { capture: true, passive: false });
  },
  dataSource(k) {
    if (!this.ds[k]) { this.ds[k] = new Cesium.CustomDataSource(k); this.viewer.dataSources.add(this.ds[k]); }
    return this.ds[k];
  },
  cluster(k, css) {
    const cl = this.dataSource(k).clustering, color = Cesium.Color.fromCssColorString(css);
    Object.assign(cl, { enabled: true, pixelRange: 40, minimumClusterSize: 5 });
    cl.clusterEvent.addEventListener((entities, c) => {
      c.billboard.show = false;
      Object.assign(c.point, { show: true, pixelSize: Math.min(34, 14 + Math.sqrt(entities.length) * 2), color: color.withAlpha(0.8),
        outlineColor: Cesium.Color.BLACK.withAlpha(0.6), outlineWidth: 1 });
      Object.assign(c.label, { show: true, text: String(entities.length), font: "600 11px system-ui, sans-serif",
        style: Cesium.LabelStyle.FILL_AND_OUTLINE, fillColor: Cesium.Color.WHITE, outlineColor: Cesium.Color.BLACK, outlineWidth: 3,
        horizontalOrigin: Cesium.HorizontalOrigin.CENTER, verticalOrigin: Cesium.VerticalOrigin.CENTER,
        pixelOffset: Cesium.Cartesian2.ZERO, eyeOffset: new Cesium.Cartesian3(0, 0, -10) });
    });
  },
  makeLayer(l, index) {
    const layer = this.viewer.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
      url: tileUrl(l), maximumLevel: l.max_zoom, credit: l.attribution }), index);
    layer.alpha = l.opacity; layer.show = !!S.on[l.id] && !held(l);
    // Luces de noche: solo en el lado oscuro del terminador (con la luz solar activada)
    if (NIGHT_LAYERS.has(l.id)) { layer.dayAlpha = 0; layer.nightAlpha = l.opacity; }
    // Foto satélite algo más sobria (God's Eye View): un poco menos de saturación y más contraste
    if (l.group === "base") { layer.saturation = 0.9; layer.contrast = 1.08; }
    return layer;
  },
  applyLayers() {
    for (const l of S.layers) {
      if (this.imagery[l.id]) this.imagery[l.id].show = !!S.on[l.id] && !held(l);
      for (const x of this.leaving[l.id] || []) x.show = !!S.on[l.id] && !held(l);
    }
    this.fade();
  },
  /** Atenúa las capas de poca resolución según lo cerca que esté la cámara (como el 2D con el zoom), mezcla las dos
   *  horas de una capa durante su fundido y funde el detalle. */
  fade() {
    const c = this.viewer.camera.positionCartographic, zoom = heightToZoom(c.height, Cesium.Math.toDegrees(c.latitude));
    for (const l of S.layers) {
      const cur = this.imagery[l.id], m = this.mix[l.id] ?? 1;
      if (!cur) continue;
      const base = lowRes(l) ? l.opacity * fadeAt(l, zoom) : l.opacity;
      if (lowRes(l) || m < 1) cur.alpha = base * m;
      for (const x of this.leaving[l.id] || []) x.alpha = base * (1 - m);
    }
    // El detalle solo se enciende al acercarse: oculto no pide teselas (con alfa 0 o minimumTerrainLevel, sí)
    const f = Math.min(1, Math.max(0, (zoom - DETAIL.from) / (DETAIL.full - DETAIL.from)));
    for (const d of this.detail) { d.show = detailOn() && f > 0; d.alpha = f; }
    this.render();
  },
  /** Lo que se ve: [oeste, sur, este, norte] en grados, o null si la cámara no mira al globo. */
  viewBox() {
    const r = this.viewer?.camera.computeViewRectangle(), deg = Cesium.Math.toDegrees;
    return r ? [deg(r.west), deg(r.south), deg(r.east), deg(r.north)] : null;
  },
  zoom() { const c = this.getCamera(); return heightToZoom(c.height, c.lat); },
  /** Otra hora de una capa sin destellos: la nueva carga encima con alfa 0 y, cuando el globo tiene sus teselas,
   *  entra en un fundido (inmediato con menos movimiento); la vieja se quita al final. Devuelve cuándo se ve. */
  setLayerTime(id) {
    const l = S.layers.find((x) => x.id === id), url = tileUrl(l), layers = this.viewer.imageryLayers;
    if (this.urls[id] === url) return Promise.resolve();
    this.urls[id] = url;
    for (const x of this.leaving[id] || []) layers.remove(x, true);       // un fundido a medias: la que salía, fuera
    const old = this.imagery[id], layer = this.makeLayer(l, old ? layers.indexOf(old) + 1 : undefined);
    this.imagery[id] = layer;
    if (!old || !old.show || !layer.show) { if (old) layers.remove(old, true); this.leaving[id] = []; this.mix[id] = 1; this.fade(); return Promise.resolve(); }
    this.leaving[id] = [old]; this.mix[id] = 0; this.fade();
    return new Promise((resolve) => this.whenTiles(() => {
      if (this.imagery[id] !== layer) return resolve();
      const t0 = performance.now(), dur = fadeMs();
      const step = () => {
        if (this.imagery[id] !== layer) return resolve();
        this.mix[id] = dur ? Math.min(1, (performance.now() - t0) / dur) : 1;
        this.fade();
        if (this.mix[id] < 1) return requestAnimationFrame(step);
        layers.remove(old, true); this.leaving[id] = []; this.fade(); resolve();
      };
      step();
    }));
  },
  /** Cuando el globo termina de cargar lo que pidió (al menos 250 ms después, o 2,5 s como mucho). */
  whenTiles(cb) {
    const globe = this.viewer.scene.globe, t0 = performance.now();
    let done = false;
    const finish = () => { if (done) return; done = true; off(); clearTimeout(timer); clearInterval(poke); cb(); };
    const off = globe.tileLoadProgressEvent.addEventListener((n) => { if (n === 0 && performance.now() - t0 >= 250) finish(); });
    const timer = setTimeout(finish, 2500);
    const poke = setInterval(() => { this.render(); if (globe.tilesLoaded && performance.now() - t0 >= 250) finish(); }, 120);
    this.render();
  },
  /** Teclado en el globo (con el foco en él): flechas para moverse, + y − para acercarse, Re Pág y Av Pág para
   *  inclinar, Q y E para girar. El 2D ya trae el suyo (MapLibre). */
  keyboard(v) {
    const el = $("view3d");
    el.tabIndex = 0;
    el.setAttribute("aria-keyshortcuts", "ArrowUp ArrowDown ArrowLeft ArrowRight + - PageUp PageDown Q E");
    el.addEventListener("keydown", (e) => {
      const keys = { ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
      const c = this.getCamera(), to = { ...c }, span = Math.min(30, c.height / 111000 * 0.25);
      if (keys[e.key]) {
        const [dx, dy] = keys[e.key], b = c.bearing * Math.PI / 180;
        to.lat = Math.max(-85, Math.min(85, c.lat + span * (dy * Math.cos(b) - dx * Math.sin(b))));
        to.lon = ((c.lon + span * (dx * Math.cos(b) + dy * Math.sin(b)) / Math.max(0.2, Math.cos(c.lat * Math.PI / 180)) + 540) % 360) - 180;
      } else if (e.key === "+" || e.key === "=") to.height = c.height / 1.6;
      else if (e.key === "-") to.height = c.height * 1.6;
      else if (e.key === "PageUp") to.pitch = Math.min(70, c.pitch + 10);
      else if (e.key === "PageDown") to.pitch = Math.max(0, c.pitch - 10);
      else if (e.key === "q" || e.key === "Q") to.bearing = c.bearing - 15;
      else if (e.key === "e" || e.key === "E") to.bearing = c.bearing + 15;
      else return;
      e.preventDefault();
      to.height = Math.max(60, Math.min(4e7, to.height));
      this.flyTo(to, 0.35);
    });
  },
  /** Cámara como la del 2D: el punto del centro de la pantalla, la distancia hasta él, el rumbo y la inclinación
   *  (0 = desde arriba). Sin globo en el centro (muy de lejos), la posición de la cámara. */
  getCamera() {
    const cam = this.viewer.camera, canvas = this.viewer.scene.canvas, deg = Cesium.Math.toDegrees;
    const bearing = ((deg(cam.heading) + 540) % 360) - 180, pitch = Math.min(70, Math.max(0, 90 + deg(cam.pitch)));
    const center = cam.pickEllipsoid(new Cesium.Cartesian2(canvas.clientWidth / 2, canvas.clientHeight / 2), this.viewer.scene.globe.ellipsoid);
    if (!center) { const c = cam.positionCartographic; return { lon: deg(c.longitude), lat: deg(c.latitude), height: c.height, bearing, pitch: 0 }; }
    // Rumbo e inclinación en el horizonte del punto mirado (como los usa lookAt), no en el de la cámara: de lejos, con
    // la curvatura, difieren varios grados
    const enu = Cesium.Matrix4.inverseTransformation(Cesium.Transforms.eastNorthUpToFixedFrame(center), new Cesium.Matrix4());
    const d = Cesium.Matrix4.multiplyByPointAsVector(enu, cam.directionWC, new Cesium.Cartesian3());
    const g = Cesium.Cartographic.fromCartesian(center);
    return { lon: deg(g.longitude), lat: deg(g.latitude), height: Cesium.Cartesian3.distance(cam.position, center),
      bearing: pitch > 0.5 ? deg(Math.atan2(d.x, d.y)) : bearing, pitch: Math.min(70, Math.max(0, 90 + deg(Math.asin(Math.max(-1, Math.min(1, d.z)))))) };
  },
  /** Punto mirado y desplazamiento de la cámara (rumbo, inclinación y distancia) para `lookAt` y los vuelos. */
  orbit(cam) {
    return [Cesium.Cartesian3.fromDegrees(cam.lon, cam.lat, 0), new Cesium.HeadingPitchRange(Cesium.Math.toRadians(cam.bearing || 0),
      Cesium.Math.toRadians(Math.min(-20, (cam.pitch || 0) - 90)), cam.height)];
  },
  setCamera() {
    const cam = this.viewer.camera, [target, hpr] = this.orbit(S);
    cam.lookAt(target, hpr);
    cam.lookAtTransform(Cesium.Matrix4.IDENTITY);
    this.aboveGround();
  },
  /** Vuelo suave hasta `to` ({lon, lat, height, bearing, pitch}); sin animación si se pide menos movimiento. */
  flyTo(to, duration = 1.6) {
    const [target, offset] = this.orbit(to);
    this.viewer.camera.flyToBoundingSphere(new Cesium.BoundingSphere(target, 0), { offset, duration: REDUCED() ? 0 : duration,
      complete: () => this.aboveGround() });
  },
  /** La altura de un enlace o del 2D no cuenta el relieve: de cerca, la cámara podía quedar enterrada (todo gris).
   *  Cuando termina de cargar el terreno, se sube por encima del suelo. */
  aboveGround() {
    const v = this.viewer, globe = v.scene.globe;
    if (!S.terrain?.length) return;
    const off = globe.tileLoadProgressEvent.addEventListener((pending) => {
      if (pending > 0) return;
      off();
      const c = v.camera.positionCartographic, ground = globe.getHeight(c);
      if (ground == null || c.height > ground + 150) return;
      v.camera.setView({ destination: Cesium.Cartesian3.fromRadians(c.longitude, c.latitude, ground + 400),
        orientation: { heading: v.camera.heading, pitch: v.camera.pitch, roll: 0 } });
      this.render();
    });
  },
  // Texto con contorno (sin caja negra) que no se hunde en el relieve de cerca y mengua de lejos
  label(text, maxDistance) {
    return text ? { text, font: "600 12px system-ui, sans-serif", style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      fillColor: Cesium.Color.WHITE, outlineColor: Cesium.Color.BLACK.withAlpha(0.85), outlineWidth: 3,
      pixelOffset: new Cesium.Cartesian2(0, -16), scaleByDistance: new Cesium.NearFarScalar(2e4, 1, 3e6, 0.7),
      disableDepthTestDistance: 5e4,
      distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, maxDistance || 1.5e6) } : undefined;
  },
  pointGraphics(color, size) {
    return { pixelSize: size, color: Cesium.Color.fromCssColorString(color).withAlpha(0.85),
      outlineColor: Cesium.Color.BLACK.withAlpha(0.7), outlineWidth: 1, scaleByDistance: new Cesium.NearFarScalar(1e5, 1, 1e7, 0.45) };
  },
  point(ds, lon, lat, h, color, size, dt, label, maxDistance) {
    ds.entities.add({ position: Cesium.Cartesian3.fromDegrees(lon, lat, h), dt,
      point: this.pointGraphics(color, size), label: this.label(label, maxDistance) });
  },
  /** Icono de una marca (con rumbo respecto al norte, no a la pantalla, si lo trae) o, sin icono, un punto. */
  markGraphics(m) {
    const img = m.icon && icon(m.icon);
    if (img) return { billboard: { image: img, scale: m.scale || 0.6, rotation: -Cesium.Math.toRadians(m.rotation || 0),
      alignedAxis: Number.isFinite(m.rotation) ? Cesium.Cartesian3.UNIT_Z : Cesium.Cartesian3.ZERO,
      scaleByDistance: new Cesium.NearFarScalar(5e4, 1, 5e6, 0.5) } };
    return { point: this.pointGraphics(m.color || "#f2c94c", m.size || 6) };
  },
  /** Posición de una marca. Si se mueve: del punto que se ve ahora al real en 3 s (sin saltos), y de ahí por su rumbo. */
  markPosition(m, e, now, horizon) {
    const h = m.alt_m || 0, here = Cesium.Cartesian3.fromDegrees(m.lon, m.lat, h);
    if (!moving(m)) return here;
    const at = (s) => Cesium.JulianDate.addSeconds(now, s, new Cesium.JulianDate());
    const ahead = (s) => { const [lon, lat] = advance(m.lon, m.lat, m.rotation, m.speed_ms * s); return Cesium.Cartesian3.fromDegrees(lon, lat, h); };
    const p = new Cesium.SampledPositionProperty();
    p.forwardExtrapolationType = Cesium.ExtrapolationType.HOLD;
    p.addSample(now, e?.position?.getValue(now) || here);
    p.addSample(at(3), ahead(3));
    p.addSample(at(horizon), ahead(horizon));
    return p;
  },
  /** Marcas con id: se mueven, se crean o se borran; las demás siguen intactas (antes se recreaba todo cada 3 s). */
  drawMarks(k, marks) {
    const ds = this.dataSource("m:" + k), live = (this.live[k] ||= new Map()), seen = new Set();
    const now = this.viewer.clock.currentTime, horizon = horizonS(k);
    let nMoving = 0;
    ds.show = !!S.overlays[k];
    ds.entities.suspendEvents();
    if (S.overlays[k]) for (const { m, item } of marks) {
      if (m.id == null) continue;
      const id = String(m.id), dt = { kind: "plugin", overlay: k, data: item }, g = this.markGraphics(m);
      seen.add(id);
      if (moving(m)) nMoving++;
      const e = live.get(id), position = this.markPosition(m, e, now, horizon);
      if (!e) { live.set(id, ds.entities.add({ position, dt, ...g, label: this.label(m.label, m.labelMaxDistance || 4e5) })); continue; }
      e.position = position; e.dt = dt;
      if (g.billboard && e.billboard) {
        e.billboard.rotation = g.billboard.rotation;
        if (e.billboard.image?.getValue() !== g.billboard.image) e.billboard.image = g.billboard.image;
      } else if (g.point && e.point) { e.point.color = g.point.color; e.point.pixelSize = g.point.pixelSize; }
      else { e.billboard = g.billboard; e.point = g.point; }
      if (e.label) e.label.text = m.label || ""; else if (m.label) e.label = this.label(m.label, m.labelMaxDistance || 4e5);
    }
    for (const [id, e] of live) if (!seen.has(id)) { ds.entities.remove(e); live.delete(id); }
    ds.entities.resumeEvents();
    this.movingCount[k] = nMoving;
    this.hold("motion", Object.values(this.movingCount).some(Boolean));
  },
  drawOverlays(only) {
    if (!this.viewer) return;
    const keys = only || Object.keys(S.overlays);
    for (const k of keys) {
      const ds = this.dataSource(k);
      const marks = PLUGIN_OV[k] ? marksOf(k) : [];
      if (PLUGIN_OV[k]) { this.drawMarks(k, marks); this.drawRaster(k); this.drawFlow(k); }
      ds.entities.suspendEvents();
      ds.entities.removeAll(); ds.show = !!S.overlays[k];
      if (S.overlays[k]) this.drawStatic(k, ds, marks);
      ds.entities.resumeEvents();
    }
    this.render();
  },
  drawStatic(k, ds, marks) {
    // Nombres por distancia: las ubicaciones se leen desde lejos; los sismos fuertes antes que los moderados
    if (k === "locations") S.data.locations.forEach((l) => this.point(ds, l.lon, l.lat, 0, "#4cc2ff", 10, { kind: "location", data: l }, l.name, 6e6));
    if (k === "quakes") S.data.quakes.forEach((f) => { const [lon, lat] = f.geometry.coordinates, m = f.properties.magnitude || 1;
      this.point(ds, lon, lat, 0, m >= 5 ? "#ff2d55" : "#ff8c42", 4 + m * 2.5, { kind: "event", data: f.properties }, m >= 4 ? `M${m}` : null,
        m >= 6 ? 8e6 : 1.5e6); });
    // Eventos con la forma de su tipo, además del color
    if (k === "events") S.data.events.forEach((f) => { const [lon, lat] = f.geometry.coordinates;
      ds.entities.add({ position: Cesium.Cartesian3.fromDegrees(lon, lat, 0), dt: { kind: "event", data: f.properties },
        billboard: { image: eventIcon(f.properties.type).canvas, scaleByDistance: new Cesium.NearFarScalar(1e5, 1, 1e7, 0.55) } }); });
    if (k === "regions") TIER1.forEach((r) => ds.entities.add({ rectangle: { coordinates: Cesium.Rectangle.fromDegrees(...r.box),
      fill: false, outline: true, outlineColor: Cesium.Color.fromCssColorString("#4cc2ff"), height: 0 } }));
    if (!PLUGIN_OV[k]) return;
    for (const { m, item } of marks) {
      if (m.id != null) continue;              // las de id las lleva drawMarks
      ds.entities.add({ position: Cesium.Cartesian3.fromDegrees(m.lon, m.lat, m.alt_m || 0), dt: { kind: "plugin", overlay: k, data: item },
        ...this.markGraphics(m), label: this.label(m.label, m.labelMaxDistance || (m.icon ? 4e5 : undefined)) });
    }
    for (const sh of shapesOf(k)) {
      const color = Cesium.Color.fromCssColorString(sh.color || "#bf5af2");
      const ring = sh.type === "polygon" ? [...sh.coords, sh.coords[0]] : sh.coords;
      if (sh.type === "polygon") ds.entities.add({ polygon: { hierarchy: Cesium.Cartesian3.fromDegreesArray(sh.coords.flat()),
        material: color.withAlpha(sh.fill ?? 0.2), height: 0 } });
      ds.entities.add({ polyline: { positions: Cesium.Cartesian3.fromDegreesArray(ring.flat()), width: sh.width || 2,
        material: sh.dash ? new Cesium.PolylineDashMaterialProperty({ color }) : color, clampToGround: true } });
    }
  },
  /** Imagen de un plugin como capa de imágenes (teselas hechas aquí), debajo de los nombres. Al cambiar de paso, la
   *  nueva aparece sobre la vieja en un fundido (FADE_MS) cuando el globo termina de cargar sus teselas. */
  drawRaster(k) {
    const r = rasterOf(k), st = this.rasters[k];
    if (r && st?.id === r.id) { st.layer.show = true; return this.render(); }
    // Si llega otra imagen a mitad de un fundido, la que salía se quita ya
    for (const l of st?.leaving || []) this.viewer.imageryLayers.remove(l, true);
    if (st?.layer && !r) { this.viewer.imageryLayers.remove(st.layer, true); this.rasters[k] = null; return this.render(); }
    if (!r) return;
    const [w, s, e, n] = r.bbox, target = r.opacity ?? 0.8;
    const provider = new Cesium.UrlTemplateImageryProvider({ url: "otea-raster://{z}/{x}/{y}", maximumLevel: 12,
      rectangle: Cesium.Rectangle.fromDegrees(w, s, e, n) });
    provider.requestImage = (x, y, level) => Promise.resolve(rasterTile(r, level, x, y) || blank());
    const labels = S.layers.find((l) => l.group === LABELS && this.imagery[l.id]);
    const layer = this.viewer.imageryLayers.addImageryProvider(provider,
      labels ? this.viewer.imageryLayers.indexOf(this.imagery[labels.id]) : undefined);
    const old = st?.layer, cur = (this.rasters[k] = { id: r.id, layer, leaving: old ? [old] : [] });
    if (old) old.alpha = target;
    layer.alpha = old ? 0 : target;
    if (!old) return this.render();
    const globe = this.viewer.scene.globe;
    let started = false;
    const start = () => {
      if (started || this.rasters[k] !== cur) return;
      started = true; off(); clearTimeout(timer);
      const t0 = performance.now(), dur = fadeMs();
      const stepFade = () => {
        if (this.rasters[k] !== cur) return;
        const f = dur ? Math.min(1, (performance.now() - t0) / dur) : 1;
        layer.alpha = target * f; old.alpha = target * (1 - f); this.render();
        if (f < 1) return requestAnimationFrame(stepFade);
        this.viewer.imageryLayers.remove(old, true); cur.leaving = []; this.render();
      };
      stepFade();
    };
    // El globo pide las teselas de la capa nueva en los siguientes fotogramas: el fundido espera al menos 300 ms y a que
    // no quede nada pendiente (o 1,2 s como mucho)
    const t0 = performance.now();
    const off = globe.tileLoadProgressEvent.addEventListener((pending) => {
      if (pending === 0 && performance.now() - t0 >= 300) start();
    });
    const timer = setTimeout(start, 1200);
    setTimeout(() => { if (globe.tilesLoaded) start(); }, 320);
    this.render();
  },
  /** Viento animado de un plugin: un lienzo WebGL2 encima del globo que se dibuja tras cada fotograma de Cesium. */
  drawFlow(k) {
    const f = flowOf(k);
    if (!f) { if (this.flowOwner === k) this.windOff(); return; }
    this.flowOwner = k;
    if (!this.wind && !this.windOn()) return;
    this.wind.setField(f);
    this.render();
  },
  windOn() {
    const c = document.createElement("canvas");
    c.className = "wind-canvas";
    c.setAttribute("aria-hidden", "true");
    $("view3d").appendChild(c);
    const gl = c.getContext("webgl2", { premultipliedAlpha: true, antialias: true });
    this.wind = gl && createWind(gl, { count: windCount() });
    if (!this.wind) { c.remove(); windUnavailable(); return false; }
    this.windGL = gl; this.windCanvas = c;
    this.windOffPost = this.viewer.scene.postRender.addEventListener(() => this.windDraw());
    this.windT = performance.now();
    this.hold("wind", !REDUCED());     // con menos movimiento, quietas: se dibujan solo cuando el globo cambia
    return true;
  },
  windOff() {
    this.flowOwner = null;
    this.windOffPost?.();
    this.wind?.destroy();
    this.windCanvas?.remove();
    this.wind = this.windGL = this.windCanvas = this.windOffPost = null;
    this.hold("wind", false);
  },
  windDraw() {
    const v = this.viewer, scene = v.scene, cam = v.camera, gl = this.windGL, c = this.windCanvas, f = this.wind?.field;
    if (!f || S.view !== "3d") return;
    if (c.width !== scene.canvas.width || c.height !== scene.canvas.height) { c.width = scene.canvas.width; c.height = scene.canvas.height; }
    gl.viewport(0, 0, c.width, c.height);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    const r = cam.computeViewRectangle(scene.globe.ellipsoid), deg = Cesium.Math.toDegrees;
    const spawn = spawnRect(f.bbox, r ? [deg(r.west), deg(r.south), deg(r.east), deg(r.north)] : f.bbox);
    if (!spawn) return;
    const now = performance.now(), dtf = Math.min(3, Math.max(0.25, (now - this.windT) / 16.7));
    this.windT = now;
    const mpp = this.getCamera().height * 2 * Math.tan((cam.frustum.fovy || 1) / 2) / Math.max(1, scene.canvas.clientHeight);
    this.wind.step({ spawn, meters: mpp * WIND_STEP * dtf, frozen: REDUCED() });
    const eye = cam.positionWC;
    const mvp = Cesium.Matrix4.multiply(cam.frustum.projectionMatrix, cam.viewMatrix, new Cesium.Matrix4());
    Cesium.Matrix4.multiply(mvp, Cesium.Matrix4.fromTranslation(eye), mvp);
    this.wind.draw({ variant: "cesium", header: CESIUM_PROJECT, tail: mpp * WIND_TAIL, uniforms: (loc) => {
      gl.uniformMatrix4fv(loc.u_mvp, false, Cesium.Matrix4.toArray(mvp));
      gl.uniform3f(loc.u_eye, eye.x, eye.y, eye.z);
    } });
    windFrame();
  },
  /** Anillo y nombre de lo elegido, siempre encima; si es una marca que se mueve, la sigue. */
  drawSelection() {
    if (!this.viewer) return;
    const ds = this.dataSource("sel"), sel = S.sel;
    ds.entities.removeAll();
    if (sel) {
      const fixed = Cesium.Cartesian3.fromDegrees(sel.lon, sel.lat, sel.alt || 0);
      const tracked = () => (sel.id != null ? this.live[sel.overlay]?.get(String(sel.id)) : null);
      const position = new Cesium.CallbackProperty((t) => tracked()?.position?.getValue(t) || fixed, false);
      const top = Number.POSITIVE_INFINITY;
      ds.entities.add({ position, point: { pixelSize: 26, color: Cesium.Color.TRANSPARENT, outlineColor: Cesium.Color.WHITE,
        outlineWidth: 3, disableDepthTestDistance: top },
      label: sel.label ? { ...this.label(sel.label, top), font: "700 13px system-ui, sans-serif", pixelOffset: new Cesium.Cartesian2(0, -24),
        scaleByDistance: undefined, disableDepthTestDistance: top } : undefined });
    }
    this.render();
  },
  drawTrail(trail) {
    const ds = this.dataSource("trail");
    ds.entities.removeAll();
    if (trail.length >= 2) ds.entities.add({ polyline: { positions: Cesium.Cartesian3.fromDegreesArrayHeights(
      trail.flatMap((p) => [p.lon, p.lat, p.alt_m || 0])), width: 2, material: Cesium.Color.fromCssColorString("#ffd60a") } });
    this.render();
  },
  setSensor(mode) {
    if (this.stage) { this.viewer.scene.postProcessStages.remove(this.stage); this.stage = null; }
    if (mode !== "none") this.stage = this.viewer.scene.postProcessStages.add(new Cesium.PostProcessStage({ fragmentShader: SHADERS[mode] }));
    this.hold("sensor", mode === "nvg");       // su ruido cambia en cada fotograma
  },
  async set3dTiles(token) {
    if (!token) { if (this.tiles) { this.tiles.show = false; this.viewer.scene.globe.show = true; } this.render(); return; }
    try {
      Cesium.Ion.defaultAccessToken = token;
      this.tiles ||= this.viewer.scene.primitives.add(await Cesium.createGooglePhotorealistic3DTileset());
      this.tiles.show = true; this.viewer.scene.globe.show = false;
    } catch (e) { toast("3D Tiles: " + e.message); }
    this.render();
  },
};

// ------------------------------------------------------------------ motor 2D (MapLibre)
const EMPTY = { type: "FeatureCollection", features: [] };
const NO_CLUSTER = ["!", ["has", "point_count"]];
const E2 = {
  map: null, ready: false,
  items: {},   // fuente -> datos: cada feature lleva solo su índice (antes, el dato entero en JSON)
  marks: {},   // overlay -> { at, list }: las marcas que se mueven se extrapolan desde `at`
  rasters: {}, // overlay -> { cur, id, tok }: cuál de sus dos capas de imagen se ve y la imagen que lleva
  slots: {},   // capa con hora -> { cur, url, tok }: cuál de sus dos capas («id» o «id~b») se ve y con qué URL
  init() {
    maplibregl.setWorkerUrl(new URL("vendor/maplibre-gl-5.0.0/maplibre-gl-csp-worker.js", document.baseURI).href);
    // Las teselas del proxy esperan además en las 6 conexiones por host del navegador: con solo 16 imágenes en curso
    // (lo de MapLibre), las que se pintan aquí sin red tardaban ~20 s en entrar en la cola
    maplibregl.setMaxParallelImageRequests(48);
    // Teselas de las imágenes de los plugins (mallas): se pintan aquí, sin red
    maplibregl.addProtocol("otea-raster", async (params) => {
      const [, id, z, x, y] = params.url.match(/^otea-raster:\/\/([^/]+)\/(\d+)\/(\d+)\/(\d+)/) || [];
      const r = RASTERS.get(decodeURIComponent(id || "")), c = (r && rasterTile(r, +z, +x, +y)) || blank();
      // ImageBitmap directo: sin codificar PNG (toBlob espera a que el hilo esté libre, y el globo casi nunca lo está)
      return { data: await createImageBitmap(c) };
    });
    this.map = new maplibregl.Map({ container: "view2d", style: "https://tiles.openfreemap.org/styles/liberty",
      center: [S.lon, S.lat], zoom: heightToZoom(S.height, S.lat), bearing: S.bearing, pitch: S.pitch, attributionControl: false,
      maxPitch: 70 });
    this.map.on("moveend", writeUrlState);
    const meter = frameMeter();
    this.map.on("render", () => meter(S.view === "2d" && (this.map.isMoving() || !!(this.wind?.field && !REDUCED()))));
    this.map.on("rotate", () => needle(this.map.getBearing()));
    // Teselas canceladas al cambiar de paso o de zoom: no son errores. El resto, a la consola como siempre
    this.map.on("error", (e) => { if (![e.error?.name, e.error?.message].includes("AbortError")) console.error(e.error || e); });
    this.map.on("style.load", () => {
      const m = this.map; m.setProjection({ type: "globe" });
      const firstSymbol = m.getStyle().layers.find((l) => l.type === "symbol")?.id;
      const rasters = orderedLayers().filter((l) => l.group !== LABELS);
      for (const l of rasters) {
        m.addSource(l.id, { type: "raster", tiles: [tileUrl(l)], tileSize: 256, maxzoom: l.max_zoom });
        m.addLayer({ id: l.id, type: "raster", source: l.id, ...this.rasterStyle(l) }, firstSymbol);
        this.slots[l.id] = { cur: l.id, url: tileUrl(l), tok: 0 };
      }
      this.relief(rasters.find((l) => l.group !== "base")?.id || firstSymbol);
      this.makeDetail(m.getLayer("hillshade") ? "hillshade" : rasters.find((l) => l.group !== "base")?.id || firstSymbol);
      // Edificios 3D del estilo encima de la foto satélite, desde z15 y solo con la vista inclinada (clic derecho y
      // arrastrar): vistos desde arriba no aportan nada y tapan la foto
      if (m.getLayer("building-3d")) {
        m.moveLayer("building-3d", firstSymbol); m.setLayerZoomRange("building-3d", 15, 24);
        // En «Ahorro» (o rebajada la calidad), sin edificios
        this.tilt = () => m.setLayoutProperty("building-3d", "visibility", qualityNow().buildings && m.getPitch() > 15 ? "visible" : "none");
        this.tilt(); m.on("pitchend", this.tilt);
      }
      for (const k of ["locations", "regions", "trail"]) m.addSource("ov-" + k, { type: "geojson", data: EMPTY });
      for (const k of Object.keys(CLUSTER_COLOR)) m.addSource("ov-" + k, { type: "geojson", data: EMPTY, cluster: true,
        clusterMaxZoom: 7, clusterRadius: 40 });
      m.addLayer({ id: "ov-regions", type: "line", source: "ov-regions", paint: { "line-color": "#4cc2ff", "line-width": 1.5, "line-dasharray": [3, 2] } });
      m.addLayer({ id: "ov-trail", type: "line", source: "ov-trail", paint: { "line-color": "#ffd60a", "line-width": 2 } });
      // Eventos con la forma de su tipo (además del color)
      for (const type of Object.keys(EVENT_COLOR)) { const { key, canvas } = eventIcon(type);
        if (!m.hasImage(key)) m.addImage(key, canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height)); }
      m.addLayer({ id: "ov-events", type: "symbol", source: "ov-events", filter: NO_CLUSTER, layout: { "icon-image": ["get", "icon"],
        "icon-allow-overlap": true } });
      m.addLayer({ id: "ov-quakes", type: "circle", source: "ov-quakes", filter: NO_CLUSTER, paint: {
        "circle-radius": ["+", 3, ["*", 2, ["coalesce", ["get", "magnitude"], 1]]],
        "circle-color": ["case", [">=", ["coalesce", ["get", "magnitude"], 0], 5], "#ff2d55", "#ff8c42"], "circle-stroke-color": "#000",
        "circle-stroke-width": 1, "circle-opacity": 0.8 } });
      for (const [k, color] of Object.entries(CLUSTER_COLOR)) {
        m.addLayer({ id: `ov-${k}-cl`, type: "circle", source: `ov-${k}`, filter: ["has", "point_count"], paint: { "circle-color": color,
          "circle-opacity": 0.8, "circle-radius": ["min", 17, ["+", 7, ["sqrt", ["get", "point_count"]]]],
          "circle-stroke-color": "#000", "circle-stroke-width": 1 } });
        m.addLayer({ id: `ov-${k}-cn`, type: "symbol", source: `ov-${k}`, filter: ["has", "point_count"],
          layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": ["Noto Sans Bold"], "text-size": 11,
            "text-allow-overlap": true }, paint: { "text-color": "#fff", "text-halo-color": "#000", "text-halo-width": 1.2 } });
      }
      // Magnitud de los sismos: los de M6 o más desde lejos; los de M4 o más al acercarse
      m.addLayer({ id: "ov-quakes-t", type: "symbol", source: "ov-quakes", filter: ["all", NO_CLUSTER, [">=", ["coalesce", ["get", "magnitude"], 0], 4]],
        layout: { "text-field": ["step", ["zoom"], ["case", [">=", ["get", "magnitude"], 6], ["concat", "M", ["to-string", ["get", "magnitude"]]], ""],
          5, ["concat", "M", ["to-string", ["get", "magnitude"]]]], "text-font": ["Noto Sans Bold"], "text-size": 11, "text-offset": [0, 1.3],
        "text-optional": true }, paint: { "text-color": "#fff", "text-halo-color": "#000", "text-halo-width": 1.3 } });
      m.addLayer({ id: "ov-locations", type: "circle", source: "ov-locations", paint: { "circle-radius": 7, "circle-color": "#4cc2ff",
        "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
      for (const k of Object.keys(PLUGIN_OV)) this.addPluginLayers(k);
      // Tus ubicaciones, con nombre por encima de las marcas de los plugins (son pocas y son lo tuyo)
      m.addLayer({ id: "ov-locations-t", type: "symbol", source: "ov-locations", minzoom: 3, layout: { "text-field": ["get", "name"],
        "text-font": ["Noto Sans Bold"], "text-size": 12, "text-offset": [0, 1.2], "text-anchor": "top", "text-allow-overlap": true },
      paint: { "text-color": "#fff", "text-halo-color": "#0b1a2a", "text-halo-width": 1.5 } });
      // La selección, encima de todo: un anillo y su nombre, que no cede ante otras etiquetas
      m.addSource("ov-sel", { type: "geojson", data: EMPTY });
      m.addLayer({ id: "ov-sel", type: "circle", source: "ov-sel", paint: { "circle-radius": 13, "circle-color": "rgba(0,0,0,0)",
        "circle-stroke-color": "#fff", "circle-stroke-width": 3 } });
      m.addLayer({ id: "ov-sel-t", type: "symbol", source: "ov-sel", layout: { "text-field": ["coalesce", ["get", "label"], ""],
        "text-font": ["Noto Sans Bold"], "text-size": 13, "text-offset": [0, -1.9], "text-allow-overlap": true, "text-ignore-placement": true },
      paint: { "text-color": "#fff", "text-halo-color": "#000", "text-halo-width": 1.6 } });
      this.ready = true; this.applyLayers(); this.applyQuality(); this.drawOverlays(); this.drawSelection(); updateImageryNote();
      this.map.once("idle", openGate);
    });
    this.map.on("click", async (e) => {
      const m = this.map, has = (ids) => ids.filter((id) => m.getLayer(id));
      const groups = [...Object.keys(CLUSTER_COLOR).map((k) => `ov-${k}-cl`), ...Object.keys(PLUGIN_OV).map((k) => `povs-${k}-cl`)];
      const group = m.queryRenderedFeatures(e.point, { layers: has(groups) })[0];
      if (group) {      // un grupo: acercarse hasta que se separe
        const zoom = await m.getSource(group.source).getClusterExpansionZoom(group.properties.cluster_id);
        return m.easeTo({ center: group.geometry.coordinates, zoom, duration: REDUCED() ? 0 : 500 });
      }
      const layers = ["ov-quakes", "ov-events", "ov-locations", ...Object.keys(PLUGIN_OV).flatMap((k) => [`pov-${k}-s`, `pov-${k}-c`, `povs-${k}-c`])];
      const f = m.queryRenderedFeatures(e.point, { layers: has(layers) })[0];
      const data = f && this.items[f.source]?.[f.properties.i];
      if (data) return pick({ kind: f.properties.kind, overlay: f.properties.ov, data }, ...f.geometry.coordinates);
      showPoint(e.lngLat.lat, e.lngLat.lng);
    });
    setInterval(() => this.tick(), 1000);
  },
  /** Sin borrón de más: el mapa base se desvanece pasado su zoom real (debajo queda el vector nítido) y las capas de
   *  datos de poca resolución (nubes, radar, mar) se atenúan de cerca. */
  rasterStyle(l) {
    const op = l.opacity, z = l.max_zoom, paint = { "raster-opacity": op, "raster-fade-duration": 150 };
    if (l.group === "base") return { maxzoom: z + 3, paint: { ...paint, "raster-opacity": ["interpolate", ["linear"], ["zoom"], z + 1, op, z + 3, 0] } };
    if (lowRes(l)) paint["raster-opacity"] = ["interpolate", ["linear"], ["zoom"], z + 1, op, ...FADE.flatMap(([fz, f]) => [fz, op * f])];
    return { paint };
  },
  /** Sombreado del relieve según el perfil del mapa base (más marcado en «Terreno») y el zoom: nada en el mundo
   *  entero (sería ruido), entero en la escala regional y algo más suave de cerca, donde ya se ve la foto. */
  shade() {
    if (!this.ready || !this.map.getLayer("hillshade")) return;
    const s = PROFILES[currentProfile()]?.shade ?? 0.3;
    this.map.setPaintProperty("hillshade", "hillshade-exaggeration",
      ["interpolate", ["linear"], ["zoom"], 2, 0, 5, s * 0.7, 9, s, 15, s * 0.75]);
  },
  /** Detalle de cerca: la ortofoto PNOA en España, desde z14, encima de la base y con un fundido hasta z15,5. */
  makeDetail(before) {
    const l = S.layers.find((x) => x.id === DETAIL.id), m = this.map;
    if (!l) return;
    DETAIL.boxes.forEach((box, i) => {
      m.addSource(`detail-${i}`, { type: "raster", tiles: [tileUrl(l)], tileSize: 256, minzoom: DETAIL.from, maxzoom: l.max_zoom, bounds: box });
      m.addLayer({ id: `detail-${i}`, type: "raster", source: `detail-${i}`, minzoom: DETAIL.from, layout: { visibility: "none" },
        paint: { "raster-opacity": ["interpolate", ["linear"], ["zoom"], DETAIL.from, 0, DETAIL.full, 1], "raster-fade-duration": 150 } },
      before);
    });
  },
  /** Perfil de calidad en marcha: densidad de píxeles, edificios 3D, terreno 3D y partículas. */
  applyQuality() {
    if (!this.ready) return;
    const q = qualityNow(), m = this.map, pref = pref3d();
    const ratio = Math.min(window.devicePixelRatio || 1, q.res);
    if (m.getPixelRatio() !== ratio) m.setPixelRatio(ratio);      // cambiarla redimensiona el lienzo: solo si cambia
    this.tilt?.();
    const terrain = !!(m.getSource("dem") && pref.terrain && q.terrain2d);
    if (terrain && !m.getTerrain()) m.setTerrain({ source: "dem", exaggeration: Number(pref.exaggeration) || 1 });
    if (!terrain && m.getTerrain()) m.setTerrain(null);
    if (this.wind && this.wind.count !== windCount() && m.getLayer("wind")) { const k = this.flowOwner; m.removeLayer("wind"); this.drawFlow(k); }
  },
  /** Lo que se ve, calculado desde el centro, el zoom, el rumbo y la inclinación. `getBounds()` no sirve aquí: con el
   *  terreno 3D lee píxeles de la GPU, y el viento lo pedía en cada fotograma. Girada o inclinada, la caja se agranda
   *  para cubrir todo lo visible. */
  viewBox() {
    const m = this.map;
    if (!m) return null;
    const c = m.getCenter(), el = m.getContainer(), w = el.clientWidth, h = el.clientHeight;
    const mpp = 40075016.686 * Math.max(0.01, Math.cos(c.lat * Math.PI / 180)) / (512 * 2 ** m.getZoom());
    const turned = Math.abs(m.getBearing()) > 0.5 || m.getPitch() > 0.5;
    const half = turned ? Math.hypot(w, h) / 2 * (1 + Math.tan(m.getPitch() * Math.PI / 180)) : 0;
    const dx = (turned ? half : w / 2) * mpp / (111320 * Math.max(0.01, Math.cos(c.lat * Math.PI / 180)));
    const dy = (turned ? half : h / 2) * mpp / 110574;
    if (dx >= 180) return [-180, Math.max(-85, c.lat - dy), 180, Math.min(85, c.lat + dy)];
    return [c.lng - dx, Math.max(-85, c.lat - dy), c.lng + dx, Math.min(85, c.lat + dy)];
  },
  zoom() { return this.map.getZoom(); },
  /** Relieve con el addon terrain: sombreado suave sobre el mapa base y, si está activado en Ajustes, terreno 3D. */
  relief(before) {
    const terrain = S.terrain?.[0];
    if (!terrain) return;
    const m = this.map, pref = { ...MAP3D_DEFAULTS, ...store.get("dt.map3d", {}) };
    const dem = () => ({ type: "raster-dem", tiles: [`/v1/tiles/${terrain.id}/{z}/{x}/{y}`], tileSize: 256, encoding: "terrarium",
      maxzoom: terrain.max_zoom });
    m.addSource("dem-shade", dem());      // fuentes separadas: MapLibre lo recomienda para sombreado y terreno
    m.addLayer({ id: "hillshade", type: "hillshade", source: "dem-shade", paint: { "hillshade-exaggeration": 0.3,
      "hillshade-shadow-color": "#0b1a2a", "hillshade-highlight-color": "#ffffff" } }, before);
    if (!pref.terrain) return;
    m.addSource("dem", dem());
    if (qualityNow().terrain2d) m.setTerrain({ source: "dem", exaggeration: Number(pref.exaggeration) || 1 });
  },
  addPluginLayers(k) {
    const m = this.map;
    m.addSource(`pos-${k}`, { type: "geojson", data: EMPTY });     // formas, por debajo de las marcas
    m.addLayer({ id: `pos-${k}-f`, type: "fill", source: `pos-${k}`, filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "fill-color": ["coalesce", ["get", "color"], "#bf5af2"], "fill-opacity": ["coalesce", ["get", "fill"], 0.2] } });
    m.addLayer({ id: `pos-${k}-l`, type: "line", source: `pos-${k}`,
      paint: { "line-color": ["coalesce", ["get", "color"], "#bf5af2"], "line-width": ["coalesce", ["get", "width"], 2] } });
    const circle = { "circle-radius": ["coalesce", ["get", "radius"], 4], "circle-color": ["coalesce", ["get", "color"], "#f2c94c"],
      "circle-stroke-color": "#000", "circle-stroke-width": 1 };
    const text = { "text-field": labelByZoom, "text-size": 10, "text-font": ["Noto Sans Regular"], "text-optional": true };
    const halo = { "text-color": "#fff", "text-halo-color": "#000", "text-halo-width": 1 };
    // Marcas fijas sin id (cámaras, estaciones, avisos): agrupadas de lejos, con su número
    m.addSource(`povs-${k}`, { type: "geojson", data: EMPTY, cluster: true, clusterMaxZoom: 10, clusterRadius: 40, clusterMinPoints: 5 });
    m.addLayer({ id: `povs-${k}-c`, type: "circle", source: `povs-${k}`, filter: NO_CLUSTER, paint: circle });
    m.addLayer({ id: `povs-${k}-t`, type: "symbol", source: `povs-${k}`, filter: NO_CLUSTER,
      layout: { ...text, "text-offset": [0, 1.1], "text-anchor": "top" }, paint: halo });
    m.addLayer({ id: `povs-${k}-cl`, type: "circle", source: `povs-${k}`, filter: ["has", "point_count"], paint: { "circle-color": PLUGIN_CLUSTER,
      "circle-opacity": 0.85, "circle-radius": ["min", 17, ["+", 7, ["sqrt", ["get", "point_count"]]]],
      "circle-stroke-color": "#000", "circle-stroke-width": 1 } });
    m.addLayer({ id: `povs-${k}-cn`, type: "symbol", source: `povs-${k}`, filter: ["has", "point_count"],
      layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": ["Noto Sans Bold"], "text-size": 11, "text-allow-overlap": true },
      paint: { "text-color": "#fff", "text-halo-color": "#000", "text-halo-width": 1.2 } });
    // Marcas con id o icono (aviones, satélites): siempre sueltas
    m.addSource(`pov-${k}`, { type: "geojson", data: EMPTY });
    m.addLayer({ id: `pov-${k}-c`, type: "circle", source: `pov-${k}`, filter: ["!", ["has", "icon"]], paint: circle });
    m.addLayer({ id: `pov-${k}-t`, type: "symbol", source: `pov-${k}`, filter: ["!", ["has", "icon"]],
      layout: { ...text, "text-offset": [0, 1.1], "text-anchor": "top" }, paint: halo });
    m.addLayer({ id: `pov-${k}-s`, type: "symbol", source: `pov-${k}`, filter: ["has", "icon"],
      layout: { "icon-image": ["get", "icon"], "icon-size": ["coalesce", ["get", "scale"], 0.6],
        "icon-rotate": ["coalesce", ["get", "rotation"], 0], "icon-rotation-alignment": "map", "icon-pitch-alignment": "map",
        "icon-allow-overlap": true, ...text, "text-offset": [0, 1.4] },
      paint: halo });
  },
  ensureIcon(name) {
    if (this.map.hasImage(name)) return true;
    const c = icon(name);
    if (!c) return false;
    this.map.addImage(name, c.getContext("2d").getImageData(0, 0, c.width, c.height));
    return true;
  },
  applyLayers() {
    if (!this.ready) return;
    // «Mapa claro»: en 2D lo da el mapa vectorial del estilo, sin su versión raster encima
    for (const l of S.layers) {
      const cur = this.slots[l.id]?.cur || l.id;
      for (const id of [l.id, `${l.id}~b`]) if (this.map.getLayer(id)) this.map.setLayoutProperty(id, "visibility",
        S.on[l.id] && !held(l) && l.id !== VECTOR_2D && id === cur ? "visible" : "none");
    }
    DETAIL.boxes.forEach((_b, i) => { if (this.map.getLayer(`detail-${i}`)) this.map.setLayoutProperty(`detail-${i}`, "visibility", detailOn() ? "visible" : "none"); });
    this.shade();
  },
  /** Otra hora de una capa sin destellos: su gemela («id~b») carga la nueva invisible y, con sus teselas listas, las
   *  dos cruzan su opacidad (FADE_MS; inmediato con menos movimiento). Devuelve cuándo se ve. */
  setLayerTime(id) {
    const m = this.map, l = S.layers.find((x) => x.id === id), st = this.slots[id];
    if (!st || !m.getLayer(id)) return Promise.resolve();
    const url = tileUrl(l);
    if (st.url === url) return Promise.resolve();
    st.url = url;
    const next = st.cur === id ? `${id}~b` : id, old = st.cur, style = this.rasterStyle(l), target = style.paint["raster-opacity"];
    const opacity = (s, v, ms) => {
      m.setPaintProperty(s, "raster-opacity-transition", { duration: ms, delay: 0 });
      m.setPaintProperty(s, "raster-opacity", v);
    };
    if (!S.on[id] || held(l)) {   // apagada o aún en espera: se cambia sin más, ya entrará cuando se encienda
      m.getSource(old).setTiles([url]);
      return Promise.resolve();
    }
    if (!m.getSource(next)) {
      m.addSource(next, { type: "raster", tiles: [url], tileSize: 256, maxzoom: l.max_zoom });
      m.addLayer({ id: next, type: "raster", source: next, ...style, paint: { ...style.paint, "raster-opacity": 0 } }, old);
    } else { opacity(next, 0, 0); m.getSource(next).setTiles([url]); }
    m.setLayoutProperty(next, "visibility", "visible");
    const tok = ++st.tok;
    return new Promise((resolve) => {
      let done = false;
      const swap = () => {
        if (done) return;
        done = true; m.off("sourcedata", onData); clearTimeout(timer);
        if (tok !== st.tok) return resolve();
        const ms = fadeMs();
        opacity(next, target, ms); opacity(old, 0, ms);
        st.cur = next;
        setTimeout(() => { if (st.cur === next && m.getLayer(old)) m.setLayoutProperty(old, "visibility", "none"); resolve(); }, ms + 30);
      };
      const onData = (e) => { if (e.sourceId === next && e.tile && m.isSourceLoaded(next)) swap(); };
      m.on("sourcedata", onData);
      const timer = setTimeout(swap, 2500);
    });
  },
  getCamera() {
    const c = this.map.getCenter();
    return { lon: c.lng, lat: c.lat, height: zoomToHeight(this.map.getZoom(), c.lat), bearing: this.map.getBearing(), pitch: this.map.getPitch() };
  },
  view(cam) { return { center: [cam.lon, cam.lat], zoom: heightToZoom(cam.height, cam.lat), bearing: cam.bearing || 0, pitch: cam.pitch || 0 }; },
  setCamera() { this.map.resize(); this.map.jumpTo(this.view(S)); },
  flyTo(to, duration = 1.6) { this.map.flyTo({ ...this.view(to), duration: REDUCED() ? 0 : duration * 1000, essential: false }); },
  pt(lon, lat, kind, i, props = {}) { return { type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] },
    properties: { kind, i, ...props } }; },
  /** Rellena una fuente; `dataOf` guarda el dato de cada feature en `items`, que el clic recupera por su índice. */
  set(src, k, list, toFeature, dataOf) {
    const on = !!S.overlays[k];
    if (dataOf) this.items[src] = on ? list.map(dataOf) : [];
    this.map.getSource(src)?.setData(on ? { type: "FeatureCollection", features: list.map(toFeature) } : EMPTY);
  },
  drawOverlays(only) {
    if (!this.ready) return;
    const keys = only || Object.keys(S.overlays), same = (x) => x, props = (f) => f.properties;
    const lonLat = (f) => f.geometry.coordinates.slice(0, 2);
    if (keys.includes("locations")) this.set("ov-locations", "locations", S.data.locations,
      (l, i) => this.pt(l.lon, l.lat, "location", i, { name: l.name }), same);
    if (keys.includes("quakes")) this.set("ov-quakes", "quakes", S.data.quakes,
      (f, i) => this.pt(...lonLat(f), "event", i, { magnitude: f.properties.magnitude }), props);
    if (keys.includes("events")) this.set("ov-events", "events", S.data.events,
      (f, i) => this.pt(...lonLat(f), "event", i, { icon: eventIcon(f.properties.type).key }), props);
    if (keys.includes("regions")) this.set("ov-regions", "regions", TIER1, (r) => { const [w, s, e, n] = r.box;
      return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] } }; });
    for (const k of keys.filter((x) => PLUGIN_OV[x])) {
      const all = marksOf(k);
      this.marks[k] = { at: Date.now(), list: all.filter(({ m }) => !groupable(m)) };
      this.set(`povs-${k}`, k, all.filter(({ m }) => groupable(m)), ({ m }, i) => this.pt(m.lon, m.lat, "plugin", i, { ov: k, color: m.color,
        radius: m.size ? m.size / 2 + 1 : undefined, label: m.label, lz: m.label ? labelZoom(m, 2e5) : undefined }), ({ item }) => item);
      this.drawMarks(k);
      this.drawRaster(k);
      this.drawFlow(k);
      this.set(`pos-${k}`, k, shapesOf(k), (sh) => ({ type: "Feature",
        properties: { color: sh.color, fill: sh.fill, width: sh.width },
        geometry: sh.type === "polygon" ? { type: "Polygon", coordinates: [[...sh.coords, sh.coords[0]]] }
          : { type: "LineString", coordinates: sh.coords } }));
    }
  },
  /** Imagen de un plugin como fuente raster con teselas hechas aquí (protocolo otea-raster), bajo sus formas. Dos
   *  capas que se alternan: la nueva carga invisible y entra en un fundido (FADE_MS) cuando sus teselas están listas. */
  drawRaster(k) {
    const m = this.map, r = rasterOf(k), slots = [`prr-${k}-a`, `prr-${k}-b`];
    const st = (this.rasters[k] ||= { cur: 0, id: null, tok: 0 });
    if (!r) {
      for (const s of slots) if (m.getLayer(s)) m.setLayoutProperty(s, "visibility", "none");
      st.id = null; st.tok++;
      return;
    }
    const target = r.opacity ?? 0.8, opacity = (s, v, ms) => {
      m.setPaintProperty(s, "raster-opacity-transition", { duration: ms, delay: 0 });
      m.setPaintProperty(s, "raster-opacity", v);
    };
    if (st.id === r.id) {
      const s = slots[st.cur];
      if (m.getLayer(s)) { m.setLayoutProperty(s, "visibility", "visible"); opacity(s, target, 0); }
      return;
    }
    const first = st.id == null || !m.getLayer(slots[st.cur]);
    const next = first ? st.cur : 1 - st.cur, sid = slots[next], old = slots[1 - next];
    const url = `otea-raster://${encodeURIComponent(r.id)}/{z}/{x}/{y}`;
    if (!m.getSource(sid)) {
      m.addSource(sid, { type: "raster", tiles: [url], tileSize: 256, bounds: r.bbox, maxzoom: 12 });
      m.addLayer({ id: sid, type: "raster", source: sid, paint: { "raster-opacity": 0, "raster-fade-duration": 0 } },
        m.getLayer(`pos-${k}-f`) ? `pos-${k}-f` : undefined);
    } else { opacity(sid, 0, 0); m.getSource(sid).setTiles([url]); }
    m.setLayoutProperty(sid, "visibility", "visible");
    st.id = r.id;
    const tok = ++st.tok;
    let done = false;
    const fade = () => {
      if (done || tok !== st.tok) return;
      done = true; m.off("sourcedata", onData); clearTimeout(timer);
      opacity(sid, target, first ? 0 : fadeMs());
      if (!first && m.getLayer(old)) opacity(old, 0, fadeMs());
      st.cur = next;
    };
    const onData = (e) => { if (e.sourceId === sid && e.tile && m.isSourceLoaded(sid)) fade(); };
    m.on("sourcedata", onData);
    const timer = setTimeout(fade, 1200);
  },
  drawMarks(k) {
    const { at, list } = this.marks[k], dt = Math.min((Date.now() - at) / 1000, horizonS(k));
    let moved = false;
    this.set(`pov-${k}`, k, list, ({ m }, i) => {
      const [lon, lat] = moving(m) ? advance(m.lon, m.lat, m.rotation, m.speed_ms * dt) : [m.lon, m.lat];
      const props = { ov: k, color: m.color, radius: m.size ? m.size / 2 + 1 : undefined, label: m.label, rotation: m.rotation,
        scale: m.scale, lz: m.label ? labelZoom(m, 4e5) : undefined };
      if (m.icon && this.ensureIcon(m.icon)) props.icon = m.icon;
      if (S.sel?.overlay === k && S.sel.id != null && String(m.id) === String(S.sel.id)) { S.sel.lon = lon; S.sel.lat = lat; moved = true; }
      return this.pt(lon, lat, "plugin", i, props);
    }, ({ item }) => item);
    if (moved) this.drawSelection();
  },
  /** Viento animado de un plugin: capa propia de MapLibre (WebGL2) bajo las isolíneas de la capa, también en globo. */
  drawFlow(k) {
    const m = this.map, f = flowOf(k);
    if (!f) {
      if (this.flowOwner === k && m.getLayer("wind")) m.removeLayer("wind");
      if (this.flowOwner === k) this.flowOwner = null;
      return;
    }
    this.flowOwner = k; this.flowField = f;
    if (!m.getLayer("wind")) m.addLayer(this.windLayer(), m.getLayer(`pos-${k}-l`) ? `pos-${k}-l` : undefined);
    this.wind?.setField(f);
    m.triggerRepaint();
  },
  windLayer() {
    const self = this, m = this.map;
    let t = performance.now();
    return {
      id: "wind", type: "custom", renderingMode: "2d",
      onAdd(_map, gl) {
        self.wind = createWind(gl, { count: windCount() });
        if (!self.wind) return windUnavailable();
        self.wind.setField(self.flowField);
      },
      onRemove() { self.wind?.destroy(); self.wind = null; },
      prerender() {
        const f = self.wind?.field;
        if (!f || S.view !== "2d") return;
        self.spawn = spawnRect(f.bbox, self.viewBox());
        if (!self.spawn) return;
        const now = performance.now(), dtf = Math.min(3, Math.max(0.25, (now - t) / 16.7));
        t = now;
        self.mpp = 40075016.686 * Math.cos(m.getCenter().lat * Math.PI / 180) / (512 * 2 ** m.getZoom());
        self.wind.step({ spawn: self.spawn, meters: self.mpp * WIND_STEP * dtf, frozen: REDUCED() });
      },
      render(gl, args) {
        if (!self.wind?.field || !self.spawn || S.view !== "2d") return;
        const p = args.defaultProjectionData, sd = args.shaderData;
        self.wind.draw({ variant: sd.variantName, header: `${sd.define}\n${sd.vertexShaderPrelude}\n${MAPLIBRE_PROJECT}`,
          tail: self.mpp * WIND_TAIL, uniforms: (loc) => {
            gl.uniformMatrix4fv(loc.u_projection_matrix, false, new Float32Array(p.mainMatrix));
            if (loc.u_projection_tile_mercator_coords) gl.uniform4f(loc.u_projection_tile_mercator_coords, ...p.tileMercatorCoords);
            if (loc.u_projection_clipping_plane) gl.uniform4f(loc.u_projection_clipping_plane, ...p.clippingPlane);
            if (loc.u_projection_transition) gl.uniform1f(loc.u_projection_transition, p.projectionTransition);
            if (loc.u_projection_fallback_matrix) gl.uniformMatrix4fv(loc.u_projection_fallback_matrix, false, new Float32Array(p.fallbackMatrix));
          } });
        windFrame();
        if (!REDUCED()) m.triggerRepaint();       // las partículas se mueven: otro fotograma
      },
    };
  },
  /** En el móvil la ficha ocupa la parte de abajo: si lo elegido queda debajo, el mapa sube para dejarlo a la vista. */
  reveal(sel) {
    if (!this.ready || innerWidth > 760) return;
    const p = this.map.project([sel.lon, sel.lat]), h = this.map.getContainer().clientHeight;
    if (p.y > h * 0.45) this.map.panBy([0, p.y - h * 0.3], { duration: REDUCED() ? 0 : 300 });
  },
  /** Anillo y nombre de lo elegido (encima de todo). */
  drawSelection() {
    if (!this.ready) return;
    const sel = S.sel;
    this.map.getSource("ov-sel")?.setData(sel ? { type: "FeatureCollection", features: [{ type: "Feature",
      geometry: { type: "Point", coordinates: [sel.lon, sel.lat] }, properties: { label: sel.label || "" } }] } : EMPTY);
  },
  /** Una vez por segundo, las marcas que se mueven (aviones) avanzan por su rumbo hasta la próxima lectura. */
  tick() {
    if (!this.ready || S.view !== "2d") return;
    for (const k of Object.keys(this.marks)) if (S.overlays[k] && this.marks[k].list.some(({ m }) => moving(m))) this.drawMarks(k);
  },
  drawTrail(trail) {
    if (!this.ready) return;
    this.map.getSource("ov-trail").setData({ type: "FeatureCollection", features: trail.length > 1 ? [{ type: "Feature", properties: {},
      geometry: { type: "LineString", coordinates: trail.map((p) => [p.lon, p.lat]) } }] : [] });
  },
};

const engine = () => (S.view === "3d" ? E3 : E2);

// El cambio de motor conserva la posición (centro, distancia, rumbo e inclinación), las capas, la hora elegida de
// cada capa y la selección
function setView(v) {
  saveCamera();
  S.view = v;
  document.querySelectorAll("#viewSeg button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
  $("view3d").classList.toggle("hidden", v !== "3d");
  $("view2d").classList.toggle("hidden", v !== "2d");
  document.querySelectorAll(".only3d").forEach((e) => e.classList.toggle("hidden", v !== "3d"));
  if (E3.viewer) E3.viewer.useDefaultRenderLoop = v === "3d";     // oculto, el globo no dibuja
  const eng = engine();
  if (eng === E3 && !E3.viewer) {
    try { E3.init(); } catch (e) { console.error(e); $("view3d").replaceChildren(); return fallback2d("WebGL no funciona en este navegador"); }
  }
  else if (eng === E2 && !E2.map) E2.init();
  else {
    eng.setCamera(); for (const l of S.layers) if (l.time !== "none") eng.setLayerTime(l.id);
    eng.applyLayers(); eng.drawOverlays(); eng.drawSelection();
  }
  needle(S.bearing);
  updateAttrib(); writeUrlState();
}

/** Sin WebGL para el globo (o si deja de dibujarse), el mapa sigue en 2D con lo mismo a la vista. */
function fallback2d(reason) {
  toast(`3D no disponible (${reason}): se abre el mapa 2D`);
  const b = document.querySelector('#viewSeg button[data-v="3d"]');
  if (b) { b.disabled = true; b.title = `3D no disponible: ${reason}`; }
  if (S.view !== "2d") setView("2d");
}

// ------------------------------------------------------------------ navegación: Mundo, Mi zona y Norte
function needle(bearing) {
  const el = document.querySelector("#goNorth .needle");
  if (el) el.style.transform = `rotate(${-bearing}deg)`;
}
const WORLD_H = 2.2e7;
function goWorld() {
  saveCamera();
  engine().flyTo({ lon: S.lon, lat: 20, height: WORLD_H, bearing: 0, pitch: 0 });
}
/** Tu primera ubicación con su radio de vigilancia a la vista; sin ubicaciones, la Península y Baleares. */
function goHome() {
  const loc = S.data.locations[0];
  if (!loc) {
    toast("Sin ubicaciones todavía: haz clic en el mapa y «Guardar como ubicación»");
    return engine().flyTo({ lon: -3.7, lat: 40, height: zoomToHeight(5.4, 40), bearing: 0, pitch: 0 });
  }
  const radius = (loc.watch_radius_km || 100) * 1000;
  engine().flyTo({ lon: loc.lon, lat: loc.lat, height: Math.max(3e4, radius * 2.4), bearing: 0, pitch: 0 });
}
function goNorth() {
  saveCamera();
  engine().flyTo({ ...S, bearing: 0 });
}

// ------------------------------------------------------------------ línea de tiempo (pasado y predicción)
// Une los fotogramas de las capas con hora que estén activas (satélite, radar, rayos: el pasado) y los pasos de las
// capas de los plugins que declaran `times` (la predicción, webApi 1 aditivo). Mover la barra lleva cada capa a su
// fotograma más cercano sin pasarse y cada plugin a su paso (`setTime`). «Animar» la recorre entera.
const T = { list: [], at: null, timer: null, pending: 0 };   // pending: cargas de plugins lanzadas desde la barra
const timeLayers = () => S.layers.filter((l) => S.on[l.id] && (l.time === "datetime" || l.time === "frames") && l.frames?.length);
const timeOverlays = () => Object.entries(PLUGIN_OV).filter(([k, o]) => S.overlays[k] && o.times && S.data[k]);
function overlayTimes(k, o) { try { return o.times(S.data[k]) || []; } catch { return []; } }
function timelineList() {
  const all = new Set();
  for (const l of timeLayers()) for (const f of l.frames) all.add(f.time);
  for (const [k, o] of timeOverlays()) for (const x of overlayTimes(k, o)) all.add(x);
  return [...all].filter((x) => Number.isFinite(Date.parse(x))).sort((a, b) => Date.parse(a) - Date.parse(b));
}
/** «observación» solo si alguna capa activa tiene un fotograma a esa hora (±30 min); una predicción para una hora
 *  ya pasada (el paso 0 de la pasada, por ejemplo) es «hora pasada», no una observación. */
function timelineLabel(iso) {
  const t = Date.parse(iso);
  const observed = timeLayers().some((l) => l.frames.some((f) => Math.abs(Date.parse(f.time) - t) <= 30 * 60e3));
  const kind = t > Date.now() ? "predicción" : observed ? "observación" : "hora pasada";
  return `${fmtTime(iso, undefined, { weekday: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })} · ${kind}`;
}
/** Lo que se ve a esa hora: la fecha y, de cada capa de plugin que está en ella, su estado (modelo, pasada y plazo). */
function timelineDetail(iso) {
  const parts = [];
  for (const [k, o] of timeOverlays()) {
    try { if (o.time?.(S.data[k]) && o.status) parts.push(o.status(S.data[k])); } catch { /* sin estado */ }
  }
  return [timelineLabel(iso), ...parts].join(" · ");
}
/** La hora del mapa, siempre a la vista (también con el panel plegado). */
function renderTimeChip() {
  const chip = $("timeChip");
  if (!chip) return;
  chip.hidden = T.list.length < 2 || !T.at;
  if (!chip.hidden) chip.textContent = timelineDetail(T.at);
}
function renderTimeline() {
  let bar = $("timeBar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "timeBar";
    bar.style.cssText = "display:flex;gap:6px;align-items:center;margin-top:6px";
    bar.innerHTML = `<button type="button" id="timePrev" title="Paso atrás" aria-label="Paso atrás">◀</button>
      <input type="range" id="timeRange" min="0" max="0" value="0" style="flex:1" aria-label="Hora del mapa: pasado y predicción">
      <button type="button" id="timeNext" title="Paso adelante" aria-label="Paso adelante">▶</button>
      <button type="button" id="timeNow" title="Ir al último dato observado">Ahora</button>`;
    $("playBtn").parentElement.after(bar);
    $("timeRange").addEventListener("input", () => applyTime(T.list[Number($("timeRange").value)]));
    // Paso a paso (pausa la animación) y «Ahora»: el instante más reciente que no es futuro, o el primero si todo lo es
    const go = (to) => { if (T.timer) stop(); if (to) applyTime(to); };
    $("timePrev").addEventListener("click", () => go(T.list[Math.max(0, T.list.indexOf(T.at) - 1)]));
    $("timeNext").addEventListener("click", () => go(T.list[Math.min(T.list.length - 1, T.list.indexOf(T.at) + 1)]));
    $("timeNow").addEventListener("click", () => go(T.list.filter((x) => Date.parse(x) <= Date.now()).at(-1) || T.list[0]));
  }
  T.list = timelineList();
  bar.hidden = T.list.length < 2;
  if (bar.hidden) return;
  if (!T.at || !T.list.includes(T.at)) {
    const now = Date.now();
    T.at = T.list.reduce((best, x) => (Math.abs(Date.parse(x) - now) < Math.abs(Date.parse(best) - now) ? x : best), T.list[0]);
  }
  const range = $("timeRange");
  range.max = String(T.list.length - 1);
  range.value = String(T.list.indexOf(T.at));
  range.setAttribute("aria-valuetext", timelineLabel(T.at));
  if (!T.timer) $("playInfo").textContent = timelineLabel(T.at);
  renderTimeChip();
}
/** El fotograma de una capa para la hora `t`: el más cercano sin pasarse. */
const frameAt = (l, t) => l.frames.filter((f) => Date.parse(f.time) <= t).at(-1) || l.frames[0];
/** Lleva el mapa a la hora `iso`: cada capa a su fotograma más cercano sin pasarse, cada plugin a su paso.
 *  Devuelve cuándo está todo a la vista (las capas, tras su fundido; los plugins, tras recargar). */
function applyTime(iso) {
  if (!iso) return Promise.resolve();
  T.at = iso;
  const t = Date.parse(iso), waits = [];
  for (const l of timeLayers()) {
    const f = frameAt(l, t);
    if (S.time[l.id] === f.id) continue;
    S.time[l.id] = f.id; waits.push(engine().setLayerTime(l.id));
    const sel = document.querySelector(`[data-time="${l.id}"]`);
    if (sel) sel.value = f.id;
  }
  for (const [k, o] of timeOverlays()) {
    try {
      if (o.setTime?.(iso, S.data[k]) === false) continue;
      T.pending++;
      waits.push(loadPluginOverlay(k).finally(() => { T.pending--; }));
    } catch { /* el plugin no acepta esa hora */ }
  }
  $("timeRange").value = String(T.list.indexOf(iso));
  $("timeRange").setAttribute("aria-valuetext", timelineLabel(iso));
  $("playInfo").textContent = timelineLabel(iso);
  renderTimeChip();
  writeUrlState();
  return Promise.all(waits);
}
// Precarga: las teselas a la vista del fotograma siguiente de cada capa con hora entran en la caché del navegador
// (el proxy las sirve con max-age) antes de que la animación llegue a él. Como mucho 24 por capa.
const PRELOAD = [];
function preload(iso) {
  const eng = engine(), box = eng.viewBox?.();
  if (!iso || !box) return;
  const t = Date.parse(iso);
  for (const l of timeLayers()) {
    const f = frameAt(l, t);
    if (f.id === S.time[l.id]) continue;
    const z = Math.max(0, Math.min(l.max_zoom, Math.round(eng.zoom()) + (eng === E2 ? 1 : 0)));
    const n = 2 ** z, tx = (lon) => Math.floor((lon + 180) / 360 * n);
    const ty = (lat) => Math.floor((1 - Math.asinh(Math.tan(Math.max(-85, Math.min(85, lat)) * Math.PI / 180)) / Math.PI) / 2 * n);
    const [x0, x1, y0, y1] = [tx(box[0]), tx(box[2]), ty(box[3]), ty(box[1])];
    if ((x1 - x0 + 1) * (y1 - y0 + 1) > 24 || x1 < x0) continue;
    const q = `?${l.time === "frames" ? "frame" : "time"}=${encodeURIComponent(f.id)}`;
    for (let x = x0; x <= x1; x++) for (let y = Math.max(0, y0); y <= Math.min(n - 1, y1); y++) {
      const img = new Image();
      img.src = `/v1/tiles/${l.id}/${z}/${x}/${y}${q}`;
      PRELOAD.push(img);
    }
  }
  PRELOAD.splice(0, Math.max(0, PRELOAD.length - 200));
}
// «Animar»: cada paso espera a que el anterior se vea (sin saltarse fotogramas a medio cargar) y precarga el siguiente
const FRAME_MS = 1200;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function play() {
  const run = (T.timer = {});
  $("playBtn").textContent = "⏸ Parar";
  while (T.timer === run) {
    const t0 = performance.now(), next = T.list[(T.list.indexOf(T.at) + 1) % T.list.length];
    await Promise.race([applyTime(next), sleep(4000)]);
    if (T.timer !== run) break;
    preload(T.list[(T.list.indexOf(T.at) + 1) % T.list.length]);
    await sleep(Math.max(200, FRAME_MS - (performance.now() - t0)));
  }
}
function stop() { T.timer = null; $("playBtn").textContent = "▶ Animar"; }
$("playBtn").addEventListener("click", () => {
  if (T.timer) return stop();
  renderTimeline();
  if (T.list.length < 2) { toast("Activa una capa con hora (nubes, rayos, radar) o la predicción en malla"); return; }
  preload(T.list[(T.list.indexOf(T.at) + 1) % T.list.length]);
  play();
});
// Las capas por fotogramas (radar) cambian cada pocos minutos: se refresca su lista
setInterval(async () => {
  const live = S.layers.filter((l) => l.time === "frames" && S.on[l.id]);
  if (!live.length || T.timer) return;
  await Promise.all(live.map(loadFrames));
  for (const l of live) if (!l.frames.some((f) => f.id === S.time[l.id])) { delete S.time[l.id]; engine().setLayerTime(l.id); }
  renderLayerControls();
}, 300000);

// Diagnóstico para tools/map_check.py: cuántas capas y fuentes tiene cada motor (no deben crecer al cambiar 2D/3D)
window.oteaMap = {
  counts: () => ({
    view: S.view, sel: S.sel && { kind: S.sel.kind, lon: S.sel.lon, lat: S.sel.lat }, camera: (saveCamera(), { lon: S.lon, lat: S.lat, height: S.height, bearing: S.bearing, pitch: S.pitch }),
    profile: currentProfile(),
    quality: { key: qualityKey(), level: Q.level, res3d: E3.viewer?.resolutionScale ?? null, msaa: E3.viewer?.scene.msaaSamples ?? null,
      sse: E3.viewer?.scene.globe.maximumScreenSpaceError ?? null, pixelRatio2d: E2.ready ? E2.map.getPixelRatio() : null },
    detail: { on: detailOn(), visible: detailVisible(), note: $("detailNote")?.textContent || "" },
    coverage: [...document.querySelectorAll("[data-cov]")].map((el) => el.textContent),
    view3dDisabled: !!document.querySelector('#viewSeg button[data-v="3d"]')?.disabled,
    time: { at: T.at, playing: !!T.timer, steps: T.list.length, chip: $("timeChip")?.hidden ? null : $("timeChip")?.textContent },
    // Grados de latitud a la vista en el motor visible (sirve para comparar 2D y 3D)
    span: S.view === "2d" ? (E2.ready ? (([, s, , n]) => n - s)(E2.viewBox()) : null)
      : (() => { const r = E3.viewer?.camera.computeViewRectangle(); return r ? Cesium.Math.toDegrees(r.north - r.south) : null; })(),
    cesium: E3.viewer ? { imagery: E3.viewer.imageryLayers.length, dataSources: E3.viewer.dataSources.length,
      entities: [...Array(E3.viewer.dataSources.length).keys()].reduce((n, i) => n + E3.viewer.dataSources.get(i).entities.values.length, 0),
      primitives: E3.viewer.scene.primitives.length } : null,
    maplibre: E2.ready ? { layers: E2.map.getStyle().layers.length, sources: Object.keys(E2.map.getStyle().sources).length } : null,
  }),
  /** Viento animado: partículas y fotogramas por segundo de los últimos 3 s (tools/wind_perf.py). */
  windStats: () => {
    const st = WIND.stamps, eng = engine(), on = !!(eng.wind && eng.flowOwner);
    const fps = st.length > 1 ? (st.length - 1) / ((st.at(-1) - st[0]) / 1000) : 0;
    return { view: S.view, on, particles: on ? eng.wind.count : 0, fps: Math.round(fps * 10) / 10, reduced: REDUCED() };
  },
};

// ------------------------------------------------------------------ arranque
document.querySelectorAll("#viewSeg button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.v)));
document.querySelectorAll("#profileSeg button").forEach((b) => b.addEventListener("click", () => applyProfile(b.dataset.p)));
document.querySelectorAll("#qualitySeg button").forEach((b) => b.addEventListener("click", () => setQuality(b.dataset.q)));
$("detailChk").checked = store.get("dt.map.detail", true);
$("detailChk").addEventListener("change", (e) => {
  store.set("dt.map.detail", e.target.checked);
  engine().applyLayers(); updateCoverage();
});
renderQuality();
$("goWorld").addEventListener("click", goWorld);
$("goHome").addEventListener("click", goHome);
$("goNorth").addEventListener("click", goNorth);
$("infoClose").addEventListener("click", clearSelection);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && S.sel && !e.target.closest?.("input, select, textarea")) clearSelection();
});
// Panel de capas plegable; en el móvil empieza plegado (el mapa primero), y se recuerda cómo se dejó
function foldPanel(folded) {
  $("controls").classList.toggle("folded", folded);
  $("panelToggle").setAttribute("aria-expanded", String(!folded));
}
foldPanel(store.get("dt.map.panel", innerWidth <= 760 ? "folded" : "open") === "folded");
$("panelToggle").addEventListener("click", () => {
  const folded = !$("controls").classList.contains("folded");
  foldPanel(folded); store.set("dt.map.panel", folded ? "folded" : "open");
});
document.querySelectorAll("#sensorSeg button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("#sensorSeg button").forEach((x) => x.classList.toggle("on", x === b));
  E3.viewer && E3.setSensor(b.dataset.s);
}));
$("ionToken").value = store.get("dt.ionToken", "") || "";
$("ionToken").addEventListener("change", (e) => { store.set("dt.ionToken", e.target.value.trim()); E3.viewer && E3.set3dTiles(e.target.value.trim()); });

// ------------------------------------------------------------------ barra de acceso rápido
// Lo más vistoso o más usado, a un clic y sin abrir el menú. Cada botón gira la casilla de su capa (así se reutiliza
// toda su lógica: carga, URL, atribución) y su estado sale de `S`. Un botón sin su capa disponible (addon apagado) no sale.
const SVG = (inner, fill) => `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="${fill ? "currentColor" : "none"}"
  stroke="${fill ? "none" : "currentColor"}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${inner}</svg>`;
const QUICK = [
  { kind: "ov", id: "adsb-lol.aircraft", label: "Aviones", fill: true,
    icon: '<path d="M12 2.5c.8 0 1.3.7 1.3 1.5v5.5l7.2 4.3v2l-7.2-2.2v4l2 1.6v1.6L12 20.2 9.7 21.8v-1.6l2-1.6v-4l-7.2 2.2v-2l7.2-4.3V4c0-.8.5-1.5 1.3-1.5z"/>' },
  { kind: "ly", id: "rainviewer.radar", label: "Radar de lluvia",
    icon: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M12 12l6-6"/>' },
  { kind: "ly", id: "eumetview.lightning", label: "Rayos", fill: true, icon: '<path d="M13 2L5 13.5h5.5L9.5 22 19 9.5h-5.7z"/>' },
  { kind: "ly", id: "eumetview.geocolour", label: "Nubes (satélite)", icon: '<path d="M7 18a4 4 0 01-.5-7.97A5.5 5.5 0 0117 8.5a4.75 4.75 0 01.5 9.5H7z"/>' },
  { kind: "ov", id: "modelos.flechas", label: "Viento",
    icon: '<path d="M3 8h10a2.5 2.5 0 100-5M3 13h14a2.5 2.5 0 110 5h-5M3 18h5"/>' },
  { kind: "ov", id: "mar.oleaje", label: "Oleaje", icon: '<path d="M2 9q2.5-3 5 0t5 0t5 0t5 0M2 15q2.5-3 5 0t5 0t5 0t5 0"/>' },
  { kind: "ov", id: "quakes", label: "Terremotos", icon: '<path d="M2 12h4l2.5-7 4 14 2.5-7H22"/>' },
  { kind: "ov", id: "meteoalarm.zones", label: "Avisos oficiales",
    icon: '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18v.01"/>' },
  { kind: "ov", id: "trenes.trains", label: "Trenes",
    icon: '<rect x="5" y="3" width="14" height="13" rx="3"/><path d="M5 10h14M9 21l2.5-5M15 21l-2.5-5"/><circle cx="9" cy="13" r=".6"/><circle cx="15" cy="13" r=".6"/>' },
  { kind: "ov", id: "opensky.aircraft", label: "Aviones (OpenSky)", fill: true,
    icon: '<path d="M12 2.5c.8 0 1.3.7 1.3 1.5v5.5l7.2 4.3v2l-7.2-2.2v4l2 1.6v1.6L12 20.2 9.7 21.8v-1.6l2-1.6v-4l-7.2 2.2v-2l7.2-4.3V4c0-.8.5-1.5 1.3-1.5z"/>' },
  { kind: "ov", id: "aeropuertos.metar", label: "Aeropuertos y METAR", icon: '<circle cx="12" cy="12" r="8"/><path d="M12 6v12M6 12h12"/>' },
  { kind: "ov", id: "ais.barcos", label: "Barcos (AIS)", icon: '<path d="M4 15l2 5h12l2-5zM12 3v9M7 12h10"/>' },
  { kind: "ov", id: "bicis.estaciones", label: "Bicis compartidas",
    icon: '<circle cx="6" cy="16" r="3.5"/><circle cx="18" cy="16" r="3.5"/><path d="M6 16l4-7h5l3 7M10 9l3 7"/>' },
  { kind: "ov", id: "air-watch.security", label: "Seguridad aérea", icon: '<path d="M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z"/>' },
  { kind: "ov", id: "celestrak.sats", label: "Satélites", icon: '<path d="M8 4l4 4-4 4-4-4zM14 10l4 4-4 4-4-4zM4 20l5-5"/>' },
  { kind: "ov", id: "events", label: "Eventos (30 d)", icon: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/>' },
  { kind: "ov", id: "nhc.storms", label: "Ciclones", icon: '<circle cx="12" cy="12" r="2"/><path d="M12 3a9 9 0 019 9M12 21a9 9 0 01-9-9"/>' },
  { kind: "ly", id: "eumetview.fire_power", label: "Incendios", fill: true, icon: '<path d="M12 3c1 3 5 5 5 10a5 5 0 01-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-9z"/>' },
];
// La edición (Pages) elige cuáles se ofrecen y en qué orden; sin edición, todos los de siempre
const EDITION = { id: null, quick: null, profiles: null, start: null };
const QBAR = [];
const DEFAULT_HIDDEN = new Set(["trenes.trains", "opensky.aircraft", "aeropuertos.metar", "ais.barcos", "bicis.estaciones", "air-watch.security", "celestrak.sats", "events", "nhc.storms", "eumetview.fire_power"]);
const quickBox = (q) => document.querySelector(`[id="${q.kind === "ov" ? "ov_" : "ly_"}${q.id}"]`);
// Addons que están pero esperan una clave (p. ej. AIS): su botón se ve apagado y explica qué falta, en vez de desaparecer
const NEEDS_KEY = new Set();
const quickPlugin = (q) => q.id.split(".")[0];
const quickOn = (q) => !!(q.kind === "ov" ? S.overlays[q.id] : S.on[q.id]);
function syncQuickBar() {
  const bar = $("quickBar");
  if (!bar) return;
  bar.querySelectorAll("button").forEach((b) => {
    const q = QBAR[Number(b.dataset.q)];
    const quick = useProfile()?.quick;
    const wanted = !quick || quick.includes(q.id);
    const waiting = !quickBox(q) && NEEDS_KEY.has(quickPlugin(q));
    b.hidden = !wanted || (!quickBox(q) && !waiting);
    b.classList.toggle("needs-key", waiting);
    b.title = waiting ? `${q.label}: falta la clave del addon (Ajustes → Addons)` : q.label;
    b.setAttribute("aria-pressed", String(quickOn(q)));
  });
  bar.hidden = ![...bar.querySelectorAll("button")].some((b) => !b.hidden);
}
function renderQuickBar() {
  let bar = $("quickBar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "quickBar"; bar.setAttribute("role", "toolbar"); bar.setAttribute("aria-label", "Acceso rápido a capas");
    QBAR.length = 0;
    QBAR.push(...(EDITION.quick ? EDITION.quick.map((id) => QUICK.find((q) => q.id === id)).filter(Boolean)
      : QUICK.filter((q) => !DEFAULT_HIDDEN.has(q.id))));
    bar.innerHTML = QBAR.map((q, i) => `<button type="button" data-q="${i}" title="${esc(q.label)}" aria-label="${esc(q.label)}" aria-pressed="false">
      ${SVG(q.icon, q.fill)}<span>${esc(q.label)}</span></button>`).join("");
    bar.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-q]");
      const box = b && quickBox(QBAR[Number(b.dataset.q)]);
      if (b && !box && b.classList.contains("needs-key")) { toast(`${b.getAttribute("aria-label")}: añade la clave del addon en Ajustes → Addons`); return; }
      if (!box) return;
      box.checked = !box.checked;
      box.dispatchEvent(new Event("change", { bubbles: true }));
    });
    document.body.append(bar);
    document.addEventListener("change", (e) => { if (e.target.matches?.("[data-ov], [data-ly]")) syncQuickBar(); });
    api("/plugins").then((r) => { for (const p of r.data) if (p.status === "needs_key") NEEDS_KEY.add(p.id); syncQuickBar(); }).catch(() => {});
  }
  syncQuickBar();
}

/** La edición temática de Pages (static.json la trae); en una instalación propia no hay edición y se ve todo. */
async function loadEdition() {
  const boot = document.querySelector("script[data-base]");
  if (!boot) return;
  try {
    const ed = (await (await fetch(boot.dataset.base + "static.json")).json()).edition;
    const m = ed && { ...(EDITION_MAP[ed.id] || {}), ...(ed.map || {}) };
    if (m) Object.assign(EDITION, { id: ed.id, quick: m.quick || null, profiles: m.profiles || null, start: m.start || null });
  } catch { /* sin static.json: todo visible */ }
}

(async () => {
  const firstVisit = store.get("dt.map.ov", null) === null;     // antes de que nada lo guarde
  try { S.layers = (await api("/layers")).data; }
  catch (e) { toast("Capas: " + e.message); }
  // Las capas de relieve (group: terrain) no son imágenes: las usa el globo 3D como TerrainProvider
  S.terrain = S.layers.filter((l) => l.group === "terrain");
  S.layers = S.layers.filter((l) => l.group !== "terrain");
  for (const l of S.layers) if (!(l.id in S.on)) S.on[l.id] = l.default_on;
  if (URL_STATE.layers) for (const l of S.layers) S.on[l.id] = URL_STATE.layers.includes(l.id);
  await Promise.all(S.layers.filter((l) => S.on[l.id] || S.time[l.id]).map(loadFrames));   // las apagadas piden sus fotogramas al encenderse

  const reg = await loadWebPlugins();
  for (const o of reg.overlays) PLUGIN_OV[o.id] = o;
  for (const e of reg.errors) toast(`Plugin web ${e.id}: ${e.error}`);
  const saved = store.get("dt.map.ov", {});
  for (const [k, v] of Object.entries(OVERLAYS)) S.overlays[k] = saved[k] ?? v.on;
  for (const [k, o] of Object.entries(PLUGIN_OV)) S.overlays[k] = saved[k] ?? !!o.defaultOn;
  if (URL_STATE.overlays) for (const k of Object.keys(S.overlays)) S.overlays[k] = URL_STATE.overlays.includes(k);

  await loadEdition();
  USE.list = allProfiles(reg);
  if (EDITION.profiles) USE.list = EDITION.profiles.map((id) => USE.list.find((p) => p.id === id)).filter(Boolean);
  // Primera visita a una edición temática: parte de su perfil (lo guardado a mano manda después)
  const first = EDITION.start && firstVisit && !URL_STATE.layers && !URL_STATE.overlays;
  const wanted = URL_STATE.use || (first ? EDITION.start : null);
  const startUse = wanted && USE.list.some((p) => p.id === wanted && !p.keep) ? wanted : null;
  if (startUse && (first || (!URL_STATE.layers && !URL_STATE.overlays))) {   // un enlace con perfil y sin capas propias parte del perfil
    const p = USE.list.find((x) => x.id === startUse);
    for (const l of S.layers) if (!PROFILE_GROUPS.has(l.group)) S.on[l.id] = (p.layers || []).includes(l.id);
    for (const k of Object.keys(S.overlays)) S.overlays[k] = (p.overlays || []).includes(k);
    await Promise.all(S.layers.filter((l) => S.on[l.id] && !l.frames).map(loadFrames));
  }
  renderLayerControls();
  syncUse();
  renderQuickBar();
  setView(URL_STATE.view || "3d");
  if (store.get("dt.ionToken")) E3.set3dTiles(store.get("dt.ionToken"));
  schedulePluginOverlays();      // sin esperar a los datos del core: la predicción salía ~12 s tarde
  if (URL_STATE.point) showPoint(...URL_STATE.point);      // el punto de un enlace compartido
  await loadData();
  setInterval(loadData, 300000);
})();

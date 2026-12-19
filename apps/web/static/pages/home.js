// Portada de la edición Pages: un mapa 2D en vivo con las alertas al lado y, debajo, comunidades → ciudad → mi ubicación.
// Lee static.json, pages/resumen.json y pages/provincias.geojson (los escribe tools/export_static.py); la búsqueda y «Mi ubicación» pasan por el
// service worker (v1/geocode en vivo y v1/locations, que guarda el punto solo en este navegador).
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LEVELS = { yellow: 1, orange: 2, red: 3 };
const SKY = { 0: "☀️", 1: "🌤️", 2: "⛅", 3: "☁️", 45: "🌫️", 48: "🌫️", 51: "🌦️", 53: "🌦️", 55: "🌧️", 61: "🌦️", 63: "🌧️",
  65: "🌧️", 71: "🌨️", 73: "🌨️", 75: "❄️", 80: "🌦️", 81: "🌧️", 82: "⛈️", 95: "⛈️", 96: "⛈️", 99: "⛈️" };

const LANDING = { alertas: "v2/alertas.html", transporte: "v2/transporte.html" };
let site, summary, communityOf = {};

function go(locationId, hash = "") {
  try {
    localStorage.setItem("otea.v2.location", JSON.stringify(locationId));
    localStorage.setItem("dt.location", JSON.stringify(locationId));
  } catch { /* sin almacenamiento: la V2 abrirá su primera ubicación */ }
  // Cada edición abre su vista natural (p. ej. el mapa en Transporte); «landing» es una ruta relativa a la portada
  location.href = (site?.edition?.landing || LANDING[site?.edition?.id] || "v2/") + hash;
}
const status = (msg) => { $("#status").textContent = msg || ""; };

async function addPoint(p) {
  const resp = await fetch("v1/locations", { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify(p) });
  const body = await resp.json();
  if (!resp.ok) throw new Error(body?.error?.message || resp.statusText);
  return body.data;
}
function nearestCity(lat, lon) {
  let best = null;
  for (const c of site.cities) {
    const d = Math.hypot(c.lat - lat, (c.lon - lon) * Math.cos((lat * Math.PI) / 180));
    if (c.location_id && (!best || d < best.d)) best = { ...c, d };
  }
  return best;
}

// ---------------------------------------------------------------- mi ubicación y búsqueda
$("#here").addEventListener("click", () => {
  if (!navigator.geolocation) { status("Este navegador no da la ubicación. Busca tu pueblo o elige tu ciudad."); return; }
  status("Pidiendo tu ubicación…");
  navigator.geolocation.getCurrentPosition(async (pos) => {
    const { latitude: lat, longitude: lon } = pos.coords;
    const near = nearestCity(lat, lon);
    try {
      const loc = await addPoint({ name: near ? `Mi ubicación · cerca de ${near.name}` : "Mi ubicación", lat, lon,
        timezone: near?.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone, country: "España" });
      go(loc.id);
    } catch (err) { status(`No se pudo guardar tu punto: ${err.message}`); }
  }, (err) => status(err.code === 1 ? "Sin permiso de ubicación: busca tu pueblo o elige tu ciudad." :
    "No se pudo obtener la ubicación. Prueba a buscar tu pueblo."), { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
});

$("#searchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("#search").value.trim();
  if (q.length < 2) return;
  status("Buscando…");
  try {
    const resp = await fetch(`v1/geocode?q=${encodeURIComponent(q)}&count=6`);
    const body = await resp.json();
    if (!resp.ok) throw new Error(body?.error?.message || resp.statusText);
    const rows = body.data || [];
    status(rows.length ? "" : "No encuentro ese lugar.");
    $("#results").innerHTML = rows.map((r, i) => `<li><button type="button" data-i="${i}">${esc(r.name)}
      <small>${esc([r.admin2, r.admin1, r.country].filter(Boolean).join(" · "))}</small></button></li>`).join("");
    $("#results").onclick = async (ev) => {
      const b = ev.target.closest("button[data-i]");
      if (!b) return;
      const r = rows[Number(b.dataset.i)];
      try { go((await addPoint(r)).id); } catch (err) { status(err.message); }
    };
  } catch (err) { status(`La búsqueda no responde: ${err.message}`); }
});

// ---------------------------------------------------------------- mapa de comunidades
function project(lon, lat) {
  // Península y Baleares en equirectangular con cos(40°); Canarias, en un recuadro abajo a la izquierda
  if (lat < 30) return [70 + (lon + 18.4) * 62 * 0.9, 610 + (29.5 - lat) * 62];
  return [(lon + 9.6) * 76.6 * 0.766 + 40, (44.1 - lat) * 76.6 + 20];
}
function pathOf(geom) {
  const polys = geom.type === "MultiPolygon" ? geom.coordinates : [geom.coordinates];
  return polys.map((p) => p.map((ring) => "M" + ring.map(([x, y]) => project(x, y).map((v) => v.toFixed(1)).join(",")).join("L") + "Z").join("")).join("");
}
function levelOf(slug) {
  return Math.max(0, ...site.cities.filter((c) => c.community === slug)
    .map((c) => LEVELS[summary.cities?.[c.slug]?.alert_level] || 0));
}
// ---------------------------------------------------------------- mapa en vivo (España o Mundo) y alertas
// Un mapa 2D estático (SVG de comunidades o la imagen del mundo) con lo que ocurre ahora pintado encima. El modo que se
// ofrece depende de la edición: Tiempo pinta temperaturas, Alertas pinta avisos y eventos, Transporte pinta trenes.
const EDITION_MODES = { global: ["avisos", "tiempo", "eventos", "trenes"], tiempo: ["tiempo", "avisos"], alertas: ["avisos", "eventos"], transporte: ["trenes", "avisos"] };
const START_MODE = { global: "avisos", tiempo: "tiempo", alertas: "avisos", transporte: "trenes" };
const WORLD_EDITIONS = new Set(["global", "alertas"]);
const MODE_LABEL = { avisos: "Avisos", tiempo: "Temperatura", eventos: "Eventos", trenes: "Trenes" };
const LEVEL_COLOR = { red: "#e2574c", orange: "#ec9a4a", yellow: "#e8cf5b", green: "#5fd0a5" };
const LEVEL_NAME = { red: "Rojo", orange: "Naranja", yellow: "Amarillo", green: "Informativo" };
const EVENT = { earthquake: ["Terremoto", "#ff8c42"], fire: ["Incendio", "#ff3b30"], tropical_cyclone: ["Ciclón", "#bf5af2"], storm: ["Tormenta", "#bf5af2"],
  volcano: ["Volcán", "#ff2d55"], flood: ["Inundación", "#0a84ff"], drought: ["Sequía", "#d4a017"], dust: ["Polvo", "#c8a165"], road_incident: ["Carretera", "#ff9f0a"],
  other: ["Otro", "#aaaaaa"] };
const SPAIN_BOX = { lon: [-19, 5.5], lat: [26.5, 44.5] };
const eventOf = (e) => EVENT[e.type] || EVENT.other;
const magText = (e) => (e.type === "earthquake" && e.mag != null ? " M" + e.mag : "");
/** Lo que más importa primero: ciclones y volcanes, luego los terremotos fuertes; los focos de calor, de relleno. */
const weight = (e) => (e.type === "tropical_cyclone" || e.type === "volcano" ? 100 : e.type === "earthquake" ? 10 * (e.mag ?? 0)
  : e.type === "storm" || e.type === "flood" ? 50 : e.type === "fire" ? 15 : 5);
function topEvents(list, n) {
  const out = [], fires = { n: 0 };
  for (const e of [...list].sort((a, b) => weight(b) - weight(a) || (b.at || "").localeCompare(a.at || ""))) {
    if (e.type === "fire" && fires.n++ >= 6) continue;
    out.push(e);
    if (out.length >= n) break;
  }
  return out;
}
const inSpain = (e) => e.lon > SPAIN_BOX.lon[0] && e.lon < SPAIN_BOX.lon[1] && e.lat > SPAIN_BOX.lat[0] && e.lat < SPAIN_BOX.lat[1];

const V = { sel: null, scope: "es", mode: "avisos", hl: null, geo: null, paths: new Map(), ed: "global" };
const modes = () => EDITION_MODES[V.ed] || EDITION_MODES.global;
const ago = (iso) => {
  const m = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60000));
  return m < 60 ? `hace ${m} min` : m < 2880 ? `hace ${Math.round(m / 60)} h` : `hace ${Math.round(m / 1440)} días`;
};

function worldXY(lon, lat) { return [((lon + 180) / 360) * 1024, ((90 - lat) / 180) * 512]; }
const xy = (e) => (V.scope === "mundo" ? worldXY(e.lon, e.lat) : project(e.lon, e.lat));

/** Temperatura media de las ciudades de una comunidad (para colorearla en el modo Temperatura). */
function communityTemp(slug) {
  const ts = site.cities.filter((c) => c.community === slug).map((c) => summary.cities?.[c.slug]?.temperature).filter((t) => t != null);
  return ts.length ? ts.reduce((a, b) => a + b, 0) / ts.length : null;
}
const tempColor = (t) => `hsl(${Math.round(225 - Math.min(Math.max((t + 5) / 40, 0), 1) * 215)} 58% 44%)`;
const dotR = (e) => (e.type === "earthquake" ? Math.max(3.5, 1.5 + (e.mag ?? 1) * 2) : 5);

// ---- datos de cada vista
function liveEvents() {
  const all = (summary.events || []).filter((e) => e.type !== "road_incident" || V.scope === "es");
  return V.scope === "mundo" ? all.filter((e) => e.type !== "road_incident") : all.filter(inSpain);
}
function alertRows() {
  if (V.scope === "mundo" || V.mode === "eventos") {
    const ev = topEvents(liveEvents().filter((e) => V.scope === "es" || e.type !== "earthquake" || (e.mag ?? 0) >= 4.5), 40);
    return ev.map((e, i) => ({ kind: "event", e, i, c: eventOf(e)[1], head: `<em>${eventOf(e)[0]}${magText(e)}</em>`,
      sub: `${esc(e.title || "")} · ${ago(e.at)}` }));
  }
  if (V.mode === "trenes") {
    const t = summary.trains || {};
    const head = t.total ? [{ kind: "info", c: "#5fd0a5", head: `<em>${t.total} trenes en la red</em>`, sub: `${t.late} con retraso · ${t.cancelled} cancelados` }] : [];
    return head.concat((summary.train_alerts || []).sort((a, b) => (LEVELS[b.level] || 0) - (LEVELS[a.level] || 0)).slice(0, 40).map((a, i) => ({
      kind: "train", a, i, c: LEVEL_COLOR[a.level] || LEVEL_COLOR.green, head: `<em>${LEVEL_NAME[a.level] || "Aviso"}</em> · ${esc(a.where || "Renfe")}`, sub: esc(a.text) })));
  }
  return (summary.alerts || []).map((g, i) => ({ kind: "alert", g, i, c: LEVEL_COLOR[g.level], head: `<em>${LEVEL_NAME[g.level]}</em> · ${esc(g.event || "")}`,
    sub: `${esc(g.zones.slice(0, 3).join(", "))}${g.zones.length > 3 ? " y más" : ""}` }));
}

// ---- mapa
async function loadGeo() {
  if (!V.geo) V.geo = await (await fetch("pages/provincias.geojson")).json();
  return V.geo;
}
function esBox(geo) {
  const box = () => ({ x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity });
  const all = box(), canarias = box();
  for (const f of geo.features) {
    const polys = f.geometry.type === "MultiPolygon" ? f.geometry.coordinates : [f.geometry.coordinates];
    for (const ring of polys.flat()) for (const [lon, lat] of ring) {
      const [x, y] = project(lon, lat);
      for (const b of f.properties.community === "canarias" ? [all, canarias] : [all]) {
        b.x0 = Math.min(b.x0, x); b.y0 = Math.min(b.y0, y); b.x1 = Math.max(b.x1, x); b.y1 = Math.max(b.y1, y);
      }
    }
  }
  return { all, canarias };
}
function dots(list, cls) {
  return list.map((e, i) => {
    const [x, y] = xy(e);
    const fill = cls === "tr" ? (e.x ? "#ff453a" : "#ff9f0a") : eventOf(e)[1];
    const tip = cls === "tr" ? `${e.n || "Tren"} · ${e.x ? "cancelado" : "+" + Math.round(e.d / 60) + " min"}` : `${eventOf(e)[0]}${magText(e)} · ${e.title || ""}`;
    return `<circle class="${cls}" data-i="${i}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${cls === "tr" ? 4 : dotR(e).toFixed(1)}" fill="${fill}"><title>${esc(tip)}</title></circle>`;
  }).join("");
}

async function drawMap() {
  const svg = $("#map");
  svg.style.height = V.scope === "mundo" ? "auto" : "";     // el mundo es 2:1: sin bandas vacías
  svg.classList.remove("satmap");
  if (V.scope === "mundo") {
    svg.setAttribute("viewBox", "0 0 1024 512");
    svg.setAttribute("aria-label", "Mapa del mundo con los eventos recientes");
    // Natural Earth II (dominio público) en teselas de 256 px: x de 0 a 3 hacia el este, y = 1 al norte
    const tiles = [0, 1, 2, 3].flatMap((x) => [1, 0].map((y) => `<image class="worldimg" href="pages/world/${x}/${y}.jpg" x="${x * 256}" y="${(1 - y) * 256}" width="256" height="256"/>`)).join("");
    const ev = liveEvents().filter((e) => e.type !== "earthquake" || (e.mag ?? 0) >= 4);
    svg.innerHTML = tiles + dots(ev, "ev") + hlMark();
    return;
  }
  const geo = await loadGeo();
  const { all, canarias } = esBox(geo);
  svg.setAttribute("aria-label", "Mapa de España por comunidades, en vivo");
  const pad = 14;
  svg.setAttribute("viewBox", `${all.x0 - pad} ${all.y0 - pad} ${all.x1 - all.x0 + 2 * pad} ${all.y1 - all.y0 + 2 * pad}`);
  const hlCom = V.hl?.communities;
  const provs = geo.features.map((f) => {
    const slug = f.properties.community;
    let d = V.paths.get(f);
    if (!d) V.paths.set(f, (d = pathOf(f.geometry)));
    let cls = "prov", style = "";
    if (V.mode === "avisos") cls += " " + (["", "yellow", "orange", "red"][levelOf(slug)] || "");
    else if (V.mode === "tiempo") { const t = communityTemp(slug); if (t != null) style = ` style="fill:${tempColor(t)}"`; }
    if (hlCom?.has(slug)) cls += " hl";
    if (slug === V.sel) cls += " selected";
    return `<path d="${d}" class="${cls}" data-c="${esc(slug)}"${style}><title>${esc(f.properties.name)}</title></path>`;
  }).join("");
  const cities = site.cities.filter((c) => c.location_id).map((c) => {
    const [x, y] = project(c.lon, c.lat), t = summary.cities?.[c.slug]?.temperature;
    const temp = V.mode === "tiempo" && t != null ? `<text class="ctemp" x="${(x + 7).toFixed(1)}" y="${(y + 5).toFixed(1)}">${Math.round(t)}°</text>` : "";
    return `<circle class="city" data-loc="${esc(c.location_id)}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${V.mode === "tiempo" ? 4 : 3.2}"><title>${esc(c.name)}${t != null ? ` · ${Math.round(t)}°` : ""}</title></circle>${temp}`;
  }).join("");
  const layer = V.mode === "eventos" ? dots(liveEvents(), "ev") : V.mode === "trenes" ? dots((summary.trains?.items || []), "tr") : "";
  // Fondo satélite estático (NASA Blue Marble): las mismas coordenadas que project(), con Canarias en su recuadro
  const sat = `<image class="sat" href="pages/sat/peninsula.jpg" x="16.5" y="12.3" width="856.8" height="666.5" preserveAspectRatio="none"/>`
    + `<image class="sat" href="pages/sat/canarias.jpg" x="70" y="610" width="284.6" height="124" preserveAspectRatio="none"/>`;
  svg.classList.add("satmap");
  svg.innerHTML = sat + provs + `<rect x="${canarias.x0 - 10}" y="${canarias.y0 - 10}" width="${canarias.x1 - canarias.x0 + 20}"
    height="${canarias.y1 - canarias.y0 + 20}" rx="10" class="inset"/>` + layer + cities + hlMark();
}
function hlMark() {
  const p = V.hl?.pt;
  if (!p) return "";
  const [x, y] = xy(p);
  return `<circle class="pulse" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="12"/>`;
}

function legend() {
  const dot = (c, t) => `<i style="background:${c}"></i>${t}`;
  const L = V.scope === "mundo" ? [dot("#ff8c42", "terremoto (tamaño = magnitud)"), dot("#bf5af2", "ciclón o tormenta"), dot("#ff3b30", "incendio o volcán"), dot("#0a84ff", "inundación")]
    : V.mode === "avisos" ? [dot(LEVEL_COLOR.yellow, "amarillo"), dot(LEVEL_COLOR.orange, "naranja"), dot(LEVEL_COLOR.red, "rojo"), "avisos vigentes por comunidad"]
    : V.mode === "tiempo" ? [dot(tempColor(0), "frío"), dot(tempColor(15), "templado"), dot(tempColor(30), "calor"), "temperatura media por comunidad"]
    : V.mode === "trenes" ? [dot("#ff9f0a", "retraso ≥ 5 min"), dot("#ff453a", "cancelado"), `${summary.trains?.total ?? 0} trenes en la red`]
    : [dot("#ff8c42", "terremoto"), dot("#ff3b30", "incendio"), dot("#bf5af2", "ciclón"), dot("#0a84ff", "inundación"), "últimos 30 días"];
  $("#legend").innerHTML = L.join(" ") + (V.scope === "es" ? ' <span class="credit">Imagen: NASA Blue Marble</span>' : "");
}

// ---- panel de alertas
function renderPanel() {
  const rows = alertRows();
  const real = rows.filter((r) => r.kind !== "info");
  $("#alertsCount").textContent = real.length;
  $("#alertsTitle").textContent = V.scope === "mundo" ? "Eventos en el mundo" : V.mode === "eventos" ? "Eventos recientes" : V.mode === "trenes" ? "La red ferroviaria" : "Alertas ahora";
  const generated = site.generated_at ? `Actualizado ${ago(site.generated_at)}` : "";
  $("#stamp").textContent = generated;
  $("#alerts").innerHTML = rows.length ? rows.map((r, i) => `<li><button type="button" style="--c:${r.c}" data-r="${i}" aria-pressed="${V.hl?.row === i}"><b>${r.head}</b><small>${r.sub}</small></button></li>`).join("")
    : `<li class="none">${V.scope === "mundo" ? "Sin eventos recientes." : "Sin avisos vigentes ahora mismo."}</li>`;
  $("#alerts").onclick = (e) => {
    const i = e.target.closest("[data-r]")?.dataset.r;
    if (i == null) return;
    const r = rows[Number(i)];
    if (r.kind === "alert") V.hl = { row: Number(i), communities: new Set(r.g.cities.map((s) => communityOf[s])) };
    else if (r.kind === "event") V.hl = { row: Number(i), pt: r.e };
    else if (r.kind === "train" && r.a.lat != null) V.hl = { row: Number(i), pt: { lon: r.a.lon, lat: r.a.lat } };
    else V.hl = null;
    redraw();
  };
  $("#openMap").href = V.mode === "trenes" && V.scope === "es" ? "v2/transporte.html" : "v2/alertas.html";
  $("#openMap").textContent = V.mode === "trenes" && V.scope === "es" ? "Abrir Transporte en vivo ›" : V.scope === "mundo" ? "Abrir el mapa del mundo ›" : "Ver todas las alertas ›";
  if (V.scope === "mundo") $("#openMap").href = "v2/mapa.html#20,0,1.80;v=3d;pf=riesgos";
}

function renderModes() {
  const ms = V.scope === "mundo" ? ["eventos"] : modes();
  $("#modes").hidden = ms.length < 2;
  $("#modes").innerHTML = ms.map((m) => `<button type="button" data-m="${m}" aria-pressed="${m === V.mode}">${MODE_LABEL[m]}</button>`).join("");
  $("#scope").hidden = !WORLD_EDITIONS.has(V.ed);
  $("#scope").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.s === V.scope)));
}
async function redraw() {
  renderModes(); legend(); renderPanel();
  await drawMap();
}

function wireLive() {
  $("#modes").onclick = (e) => { const m = e.target.closest("[data-m]")?.dataset.m; if (m) { V.mode = m; V.hl = null; redraw(); } };
  $("#scope").onclick = (e) => {
    const s = e.target.closest("[data-s]")?.dataset.s;
    if (!s || s === V.scope) return;
    V.scope = s; V.hl = null;
    if (s === "mundo") V.mode = "eventos";
    else if (!modes().includes(V.mode)) V.mode = START_MODE[V.ed] || modes()[0];
    redraw();
  };
  const svg = $("#map");
  svg.addEventListener("click", (e) => {
    const city = e.target.closest("[data-loc]");
    if (city) return go(city.dataset.loc);
    const p = e.target.closest("[data-c]");
    if (p && V.scope === "es") { showCommunity(p.dataset.c); $("#places").scrollIntoView({ behavior: "smooth", block: "nearest" }); }
  });
  svg.addEventListener("mouseover", (e) => {
    const c = e.target.closest("[data-c]")?.dataset.c;
    svg.querySelectorAll(".prov").forEach((p) => p.classList.toggle("hover", p.dataset.c === c));
  });
}

// ---------------------------------------------------------------- listas
function cityRow(c) {
  const s = summary.cities?.[c.slug] || {};
  const t = s.temperature != null ? `${Math.round(s.temperature)}°` : "—";
  const range = s.max != null ? `<small>${Math.round(s.min)}° / ${Math.round(s.max)}°</small>` : "";
  const lv = s.alert_level ? `<span class="badge ${s.alert_level}" title="Aviso ${s.alert_level}"></span>` : "";
  return `<li><a href="c/${esc(c.community)}/${esc(c.slug)}/" data-loc="${esc(c.location_id)}">
    <span class="sky">${SKY[s.weather_code] || ""}</span><span class="name">${esc(c.name)}<small>${esc(c.province)}</small></span>
    ${lv}<span class="temp">${t}${range}</span></a></li>`;
}
function showCommunity(slug) {
  const com = site.communities.find((c) => c.slug === slug);
  if (!com) return;
  $("#listTitle").innerHTML = `<button type="button" class="back" id="back">←</button> ${esc(com.name)}`;
  $("#communities").hidden = true;
  const ul = $("#cities");
  ul.hidden = false;
  ul.innerHTML = site.cities.filter((c) => c.community === slug).map(cityRow).join("");
  $("#back").onclick = () => { V.sel = null; $("#map").querySelectorAll(".prov").forEach((p) => p.classList.remove("selected")); $("#communities").hidden = false; ul.hidden = true; $("#listTitle").textContent = "Elige una comunidad"; };
  V.sel = slug;
  $("#map").querySelectorAll(".prov").forEach((p) => p.classList.toggle("selected", p.dataset.c === slug));
  history.replaceState(null, "", `#${slug}`);
}
function showCommunities() {
  $("#communities").innerHTML = site.communities.map((c) => {
    const n = site.cities.filter((x) => x.community === c.slug).length;
    const lv = ["", "yellow", "orange", "red"][levelOf(c.slug)];
    return `<li><button type="button" data-c="${esc(c.slug)}">${lv ? `<span class="badge ${lv}"></span>` : ""}
      <span>${esc(c.name)}</span><small>${n} ${n === 1 ? "ciudad" : "ciudades"}</small></button></li>`;
  }).join("");
  $("#communities").onclick = (e) => { const b = e.target.closest("[data-c]"); if (b) showCommunity(b.dataset.c); };
  $("#cities").onclick = (e) => {
    const a = e.target.closest("a[data-loc]");
    if (!a) return;
    e.preventDefault();
    go(a.dataset.loc);
  };
}

function fresh() {
  const at = new Date(site.generated_at);
  const min = Math.max(0, Math.round((Date.now() - at) / 60000));
  $("#fresh").textContent = `Datos de hace ${min < 60 ? `${min} min` : `${Math.round(min / 60)} h`} (${at.toLocaleString("es-ES")}).`;
}

async function main() {
  [site, summary] = await Promise.all([fetch("static.json").then((r) => r.json()),
    fetch("pages/resumen.json").then((r) => r.json()).catch(() => ({ cities: {} }))]);
  // Transporte no tiene portada propia: su mapa es el visor de trenes y aviones (v2/transporte.html), no un tercer mapa
  if (site.edition?.id === "transporte") { location.replace(site.edition.landing || LANDING.transporte); return; }
  communityOf = Object.fromEntries(site.cities.map((c) => [c.slug, c.community]));
  if (site.data_repo) { $("#repoLink").href = site.data_repo; $("#dataLink").href = site.data_repo; }
  V.ed = site.edition?.id || "global";
  V.mode = START_MODE[V.ed] || "avisos";
  showCommunities();
  wireLive();
  await redraw();
  fresh();
  setInterval(fresh, 60000);
  const hash = location.hash.slice(1);
  if (site.communities.some((c) => c.slug === hash)) showCommunity(hash);
}
main().catch((err) => status(`No se pudieron cargar los datos: ${err.message}`));

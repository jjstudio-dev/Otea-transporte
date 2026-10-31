// Portada de la edición Pages: comunidades → ciudad → mi ubicación. Lee static.json, pages/resumen.json y
// pages/provincias.geojson (los escribe tools/export_static.py); la búsqueda y «Mi ubicación» pasan por el
// service worker (v1/geocode en vivo y v1/locations, que guarda el punto solo en este navegador).
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LEVELS = { yellow: 1, orange: 2, red: 3 };
const SKY = { 0: "☀️", 1: "🌤️", 2: "⛅", 3: "☁️", 45: "🌫️", 48: "🌫️", 51: "🌦️", 53: "🌦️", 55: "🌧️", 61: "🌦️", 63: "🌧️",
  65: "🌧️", 71: "🌨️", 73: "🌨️", 75: "❄️", 80: "🌦️", 81: "🌧️", 82: "⛈️", 95: "⛈️", 96: "⛈️", 99: "⛈️" };

let site, summary, communityOf = {};

function go(locationId, hash = "") {
  try {
    localStorage.setItem("otea.v2.location", JSON.stringify(locationId));
    localStorage.setItem("dt.location", JSON.stringify(locationId));
  } catch { /* sin almacenamiento: la V2 abrirá su primera ubicación */ }
  // Cada edición abre su vista natural (p. ej. el mapa en Transporte); «landing» es una ruta relativa a la portada
  location.href = (site?.edition?.landing || "v2/") + hash;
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
async function drawMap() {
  const geo = await (await fetch("pages/provincias.geojson")).json();
  const svg = $("#map");
  // Encuadre: el rectángulo de todo lo dibujado, y un marco alrededor de Canarias (va en un recuadro aparte)
  const box = () => ({ x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity });
  const all = box(), canarias = box();
  for (const f of geo.features) {
    const polys = f.geometry.type === "MultiPolygon" ? f.geometry.coordinates : [f.geometry.coordinates];
    for (const ring of polys.flat()) {
      for (const [lon, lat] of ring) {
        const [x, y] = project(lon, lat);
        for (const b of f.properties.community === "canarias" ? [all, canarias] : [all]) {
          b.x0 = Math.min(b.x0, x); b.y0 = Math.min(b.y0, y); b.x1 = Math.max(b.x1, x); b.y1 = Math.max(b.y1, y);
        }
      }
    }
  }
  const pad = 14;
  svg.setAttribute("viewBox", `${all.x0 - pad} ${all.y0 - pad} ${all.x1 - all.x0 + 2 * pad} ${all.y1 - all.y0 + 2 * pad}`);
  svg.innerHTML = geo.features.map((f) => {
    const lv = ["", "yellow", "orange", "red"][levelOf(f.properties.community)];
    return `<path d="${pathOf(f.geometry)}" class="prov ${lv}" data-c="${esc(f.properties.community)}"><title>${esc(f.properties.name)}</title></path>`;
  }).join("") + `<rect x="${canarias.x0 - 10}" y="${canarias.y0 - 10}" width="${canarias.x1 - canarias.x0 + 20}"
    height="${canarias.y1 - canarias.y0 + 20}" rx="10" class="inset"/>`;
  svg.addEventListener("click", (e) => { const p = e.target.closest("[data-c]"); if (p) showCommunity(p.dataset.c); });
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
  $("#back").onclick = () => { $("#communities").hidden = false; ul.hidden = true; $("#listTitle").textContent = "Elige una comunidad"; };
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
  communityOf = Object.fromEntries(site.cities.map((c) => [c.slug, c.community]));
  if (site.data_repo) { $("#repoLink").href = site.data_repo; $("#dataLink").href = site.data_repo; }
  showCommunities();
  await drawMap();
  fresh();
  setInterval(fresh, 60000);
  const hash = location.hash.slice(1);
  if (site.communities.some((c) => c.slug === hash)) showCommunity(hash);
}
main().catch((err) => status(`No se pudieron cargar los datos: ${err.message}`));

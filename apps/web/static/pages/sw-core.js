// Service worker de la edición Pages de Otea (tools/export_static.py). La web llama a /v1 como si hubiera
// servidor y este fichero contesta:
// - con las respuestas exportadas (v1data/_index.json: petición canónica → fichero), filtrando en el navegador
//   los parámetros volátiles (pages/static-keys.json: from, limit…);
// - con las teselas en su origen (pages/tiles.json), sin proxy;
// - con «Mi ubicación»: los lugares que añade el visitante viven solo en su navegador (Cache Storage) y sus datos
//   se piden en vivo a Open-Meteo, que no usa key; lo demás sale de la ciudad exportada más cercana;
// - y con un error claro para lo que solo existe en la edición local (escrituras, admin).
// Ninguna key llega aquí: todo lo que necesita key se ingesta en GitHub Actions.
/* global self, caches, fetch, Response, URL, Headers */
const BASE = self.OTEA_BASE || "/";
const SHELL_CACHE = "otea-pages-shell-v1";
const LOCAL_CACHE = "otea-pages-local";            // lo del visitante: puntos y preferencias
const POINTS_KEY = BASE + "__otea/points";
const PREFS_KEY = BASE + "__otea/prefs";
const SELECTED_KEY = BASE + "__otea/selected";
const INDEX_TTL_MS = 5 * 60 * 1000;
const SEVERITY = ["minor", "moderate", "severe", "extreme"];
const OM = "https://api.open-meteo.com/v1/forecast";
const OM_AIR = "https://air-quality-api.open-meteo.com/v1/air-quality";
const OM_GEO = "https://geocoding-api.open-meteo.com/v1/search";
const LIVE_MODELS = ["best_match", "ecmwf_ifs025", "icon_eu"];
const CURRENT_VARS = ["temperature_2m", "apparent_temperature", "relative_humidity_2m", "precipitation",
  "weather_code", "cloud_cover", "pressure_msl", "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "is_day"];
const SUMMARY_HOURLY = ["temperature_2m", "precipitation", "weather_code", "cloud_cover", "wind_speed_10m"];
const SUMMARY_DAILY = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum", "wind_gusts_10m_max",
  "weather_code"];
const OM_NOTICE = { source: "open-meteo", license: "CC-BY-4.0", text: "Weather data by Open-Meteo.com",
  url: "https://open-meteo.com/" };

let state = { at: 0, index: null, keys: null, tiles: null, site: null };

self.addEventListener("install", (e) => { e.waitUntil(self.skipWaiting()); });
self.addEventListener("activate", (e) => { e.waitUntil(self.clients.claim()); });
// boot.js avisa del lugar elegido en la web (V1 o V2): /digest y /nearby sin lugar responden con ese
let selectedId = null;
self.addEventListener("message", (e) => {
  if (e.data && e.data.type === "otea:selected" && typeof e.data.id === "string") {
    selectedId = e.data.id;
    e.waitUntil(writeLocal(SELECTED_KEY, selectedId));
  }
});
async function selected() {
  if (selectedId == null) selectedId = await readLocal(SELECTED_KEY, null);
  return selectedId;
}

// ---------------------------------------------------------------- datos del sitio
async function getJson(url) {
  const resp = await fetch(url, { cache: "no-cache" });
  if (!resp.ok) throw new Error(`${url}: ${resp.status}`);
  const copy = resp.clone();
  caches.open(SHELL_CACHE).then((c) => c.put(url, copy));
  return resp.json();
}
async function cachedJson(url) {
  try { return await getJson(url); } catch (err) {
    const hit = await caches.match(url);
    if (hit) return hit.json();
    throw err;
  }
}
async function site() {
  if (state.index && Date.now() - state.at < INDEX_TTL_MS) return state;
  const [index, keys, tiles, info] = await Promise.all([
    cachedJson(BASE + "v1data/_index.json"), cachedJson(BASE + "pages/static-keys.json"),
    cachedJson(BASE + "pages/tiles.json").catch(() => ({ layers: {} })), cachedJson(BASE + "static.json")]);
  state = { at: Date.now(), index, keys: new Set(keys.drop), tiles, site: info };
  return state;
}

// ---------------------------------------------------------------- respuestas
function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...extra } });
}
function envelope(data, meta = {}) {
  return { data, meta: { generated_at: new Date().toISOString(), sources: [], freshness: {}, license_notices: [],
    connectivity: "online", warnings: [], ...meta } };
}
function apiError(status, code, message, details = {}) {
  return json({ error: { code, message, details } }, status);
}
const localOnly = () => apiError(403, "STATIC_EDITION",
  "Solo en la edición local de Otea: esta web es de solo lectura y se actualiza cada 30 minutos.");

function canonical(path, params, drop) {
  const pairs = [...params.entries()].filter(([k]) => !drop.has(k)).sort((a, b) =>
    (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
  return path + (pairs.length ? "?" + pairs.map(([k, v]) => `${k}=${v}`).join("&") : "");
}
async function exported(key) {
  const st = await site();
  const entry = st.index.entries[key];
  if (!entry) return null;
  const url = BASE + "v1data/" + entry.f;
  let resp;
  try {
    resp = await fetch(url);
    if (resp.ok) { const copy = resp.clone(); caches.open(SHELL_CACHE).then((c) => c.put(url, copy)); }
  } catch { resp = await caches.match(url); }
  if (!resp) return null;
  return { entry, resp };
}
async function exportedJson(key) {
  const hit = await exported(key);
  if (!hit || !hit.entry.t.includes("json")) return hit && { ...hit, body: null };
  return { ...hit, body: await hit.resp.json() };
}
function withStaticMeta(body, st) {
  if (body && typeof body === "object" && body.meta && typeof body.meta === "object") {
    body.meta.static = { generated_at: st.index.generated_at };
  }
  return body;
}

// ---------------------------------------------------------------- filtros en el navegador
function inBbox(coords, bbox) {
  if (!bbox || !coords) return true;
  const [w, s, e, n] = bbox.split(",").map(Number);
  const [x, y] = coords;
  return x >= w && x <= e && y >= s && y <= n;
}
function firstCoord(geom) {
  if (!geom) return null;
  let c = geom.coordinates;
  while (Array.isArray(c) && Array.isArray(c[0])) c = c[0];
  return Array.isArray(c) ? c : null;
}
function filterEvents(body, q) {
  const from = q.get("from"), to = q.get("to");
  const types = q.get("types") && new Set(q.get("types").split(","));
  const sources = q.get("sources") && new Set(q.get("sources").split(","));
  const minMag = q.get("min_magnitude") != null ? Number(q.get("min_magnitude")) : null;
  const limit = q.get("limit") ? Number(q.get("limit")) : 2000;
  const feats = (body.features || []).filter((f) => {
    const p = f.properties || {};
    const t = p.started_at || p.updated_at || "";
    return (!from || t >= from) && (!to || t <= to) && (!types || types.has(p.type))
      && (!sources || sources.has(p.source)) && (minMag == null || (p.magnitude ?? -Infinity) >= minMag)
      && inBbox(firstCoord(f.geometry), q.get("bbox"));
  }).slice(0, limit);
  return { ...body, features: feats, meta: { ...(body.meta || {}), total_count: feats.length } };
}
function filterAlerts(body, q) {
  const min = q.get("min_severity") ? SEVERITY.indexOf(q.get("min_severity")) : -1;
  const sources = q.get("sources") && new Set(q.get("sources").split(","));
  const hazards = q.get("hazards") && new Set(q.get("hazards").split(","));
  const geocode = q.get("geocode");
  const alerts = (body.data?.alerts || []).filter((a) => SEVERITY.indexOf(a.severity) >= min
    && (!sources || sources.has(a.source)) && (!hazards || hazards.has(a.hazard))
    && (!geocode || (a.areas || []).some((ar) => Object.values(ar.geocodes || {}).includes(geocode))));
  const count = (k, other) => alerts.reduce((acc, a) => { const v = a[k] || other; acc[v] = (acc[v] || 0) + 1; return acc; }, {});
  return { ...body, data: { alerts, summary: { by_level: count("level", "sin nivel"), by_hazard: count("hazard", "otros") } },
    meta: { ...(body.meta || {}), total_count: alerts.length } };
}
function filterByTime(body, q) {
  const from = q.get("from"), to = q.get("to"), limit = q.get("limit") ? Number(q.get("limit")) : null;
  const keep = (t) => (!from || t >= from) && (!to || t <= to);
  if (Array.isArray(body.data)) {
    let rows = body.data.filter((r) => keep(r.t || r.at || r.time || ""));
    if (limit) rows = rows.slice(0, limit);
    return { ...body, data: rows };
  }
  if (body.data && Array.isArray(body.data.items) && limit) {
    return { ...body, data: { ...body.data, items: body.data.items.slice(0, limit) } };
  }
  if (body.data && Array.isArray(body.data.points)) {
    return { ...body, data: { ...body.data, points: body.data.points.filter((p) => keep(p[0])) } };
  }
  return body;
}

// ---------------------------------------------------------------- lo del visitante (solo en su navegador)
async function readLocal(key, fallback) {
  const hit = await (await caches.open(LOCAL_CACHE)).match(key);
  return hit ? hit.json() : fallback;
}
async function writeLocal(key, value) {
  await (await caches.open(LOCAL_CACHE)).put(key, json(value));
}
const points = () => readLocal(POINTS_KEY, []);
const isPoint = (id) => typeof id === "string" && id.startsWith("p-");
function km(a, b) {
  const r = Math.PI / 180, dlat = (b.lat - a.lat) * r, dlon = (b.lon - a.lon) * r;
  const h = Math.sin(dlat / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dlon / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}
async function nearestCity(pt) {
  const st = await site();
  let best = null;
  for (const c of st.site.cities) {
    if (!c.location_id) continue;
    const d = km(pt, c);
    if (!best || d < best.km) best = { ...c, km: d };
  }
  return best;
}
async function addPoint(body) {
  const lat = Number(body.lat), lon = Number(body.lon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) {
    return apiError(400, "INVALID_PARAMETER", "Coordenadas no válidas");
  }
  const list = await points();
  const loc = { id: "p-" + Math.random().toString(36).slice(2, 12), name: String(body.name || "Mi ubicación").slice(0, 80),
    country: body.country ?? null, admin1: body.admin1 ?? null, lat: Math.round(lat * 1e5) / 1e5,
    lon: Math.round(lon * 1e5) / 1e5, elevation_m: body.elevation_m ?? null, timezone: body.timezone || "UTC",
    site_key: `p:${lat.toFixed(3)},${lon.toFixed(3)}`, watch_radius_km: Number(body.watch_radius_km) || 150,
    sort_order: -1 - list.length, created_at: new Date().toISOString().slice(0, 19) + "Z",
    extra: { personal: true, note: "Solo en este navegador" } };
  list.push(loc);
  await writeLocal(POINTS_KEY, list);
  return json(envelope(loc), 201);
}

// ---------------------------------------------------------------- en vivo (Open-Meteo, sin key)
async function om(url, params) {
  const resp = await fetch(url + "?" + new URLSearchParams(params));
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok || body.error) throw new Error(body.reason || `HTTP ${resp.status}`);
  return body;
}
const utc = (t) => (t && t.length === 16 ? t + ":00Z" : t);
function seriesBlock(raw, block, vars, model, multi) {
  const data = raw[block] || {};
  const times = (data.time || []).map(utc);
  const series = {};
  for (const v of vars) {
    const values = data[multi ? `${v}_${model}` : v];
    series[v] = values ? times.map((t, i) => [t, values[i]]).filter((p) => p[1] != null) : [];
  }
  return series;
}
async function liveSummary(loc) {
  const raw = await om(OM, { latitude: loc.lat.toFixed(4), longitude: loc.lon.toFixed(4), timezone: "GMT",
    wind_speed_unit: "ms", models: LIVE_MODELS.join(","), current: CURRENT_VARS.join(","),
    hourly: SUMMARY_HOURLY.join(","), daily: SUMMARY_DAILY.join(","), forecast_days: 11, past_hours: 1 });
  const observed = utc(raw.current?.time);
  const current = {};
  for (const v of CURRENT_VARS) {
    const value = raw.current?.[v] ?? raw.current?.[`${v}_best_match`];
    if (typeof value === "number") current[v] = { value, observed_at: observed, source: "open-meteo" };
  }
  const issued = new Date().toISOString().slice(0, 13) + ":00:00Z";
  const hourly = {}, daily = {};
  for (const m of LIVE_MODELS) {
    hourly[m] = { issued_at: issued, series: seriesBlock(raw, "hourly", SUMMARY_HOURLY, m, true) };
    daily[m] = { issued_at: issued, series: seriesBlock(raw, "daily", SUMMARY_DAILY, m, true) };
  }
  if (raw.elevation != null && loc.elevation_m == null) loc.elevation_m = raw.elevation;
  return envelope({ location: loc, current, hourly, daily }, { sources: ["open-meteo"], license_notices: [OM_NOTICE],
    freshness: { "open-meteo": { ingested_at: new Date().toISOString(), stale: false } },
    warnings: ["En vivo para tu punto exacto (Open-Meteo, 3 modelos)"] });
}
async function liveCurrent(q) {
  const raw = await om(OM, { latitude: q.get("lat"), longitude: q.get("lon"), timezone: "GMT", wind_speed_unit: "ms",
    current: CURRENT_VARS.join(",") });
  const units = raw.current_units || {};
  const values = {};
  for (const [k, v] of Object.entries(raw.current || {})) {
    if (k === "time" || k === "interval") continue;
    const u = units[k];
    values[k] = { value: v, unit: u === "wmo code" ? "wmo" : u === "" ? null : u };
  }
  return envelope({ location: { lat: raw.latitude, lon: raw.longitude, elevation_m: raw.elevation ?? null },
    observed_at: utc(raw.current?.time), interval_s: raw.current?.interval ?? null, kind: "model_current", values },
  { sources: ["open-meteo"], license_notices: [OM_NOTICE] });
}
async function liveGeocode(q) {
  const raw = await om(OM_GEO, { name: q.get("q") || "", count: q.get("count") || 8, language: "es", format: "json" });
  const rows = (raw.results || []).map((r) => ({ name: r.name ?? null, lat: r.latitude ?? null, lon: r.longitude ?? null,
    country: r.country ?? null, country_code: r.country_code ?? null, admin1: r.admin1 ?? null, admin2: r.admin2 ?? null,
    timezone: r.timezone || "UTC", elevation_m: r.elevation ?? null, population: r.population ?? null,
    feature_code: r.feature_code ?? null }));
  return envelope(rows, { license_notices: [{ source: "open-meteo", license: "CC-BY-4.0",
    text: "Geocoding: GeoNames vía Open-Meteo", url: "https://open-meteo.com/en/docs/geocoding-api" }] });
}
async function liveForecast(loc, q) {
  const vars = (q.get("variables") || "temperature_2m,precipitation,wind_speed_10m,wind_gusts_10m,cloud_cover").split(",");
  const hours = Math.min(Number(q.get("hours") || 168), 384);
  const air = (q.get("models") || "") === "cams";
  const raw = await om(air ? OM_AIR : OM, { latitude: loc.lat.toFixed(4), longitude: loc.lon.toFixed(4), timezone: "GMT",
    hourly: vars.join(","), forecast_hours: hours, ...(air ? {} : { wind_speed_unit: "ms" }) });
  const model = air ? "cams" : "best_match";
  return envelope({ location: loc, resolution: "hourly", variables: vars,
    models: { [model]: { issued_at: new Date().toISOString().slice(0, 13) + ":00:00Z",
      series: seriesBlock(raw, "hourly", vars, model, false) } } },
  { sources: ["open-meteo"], license_notices: [OM_NOTICE] });
}

// Un punto del visitante: en vivo lo que se puede; lo demás, de la ciudad exportada más cercana
async function pointApi(path, q, id) {
  const loc = (await points()).find((p) => p.id === id);
  if (!loc) return apiError(404, "NOT_FOUND", `Ubicación desconocida: ${id}`);
  try {
    if (path === "/weather/summary") return json(await liveSummary(loc));
    if (path === "/weather/forecast") return json(await liveForecast(loc, q));
  } catch (err) {
    return apiError(503, "SOURCE_UNAVAILABLE", `Open-Meteo no responde: ${err.message}`, { source: "open-meteo" });
  }
  const city = await nearestCity(loc);
  if (!city) return apiError(404, "NOT_EXPORTED", "No hay ciudades exportadas");
  const q2 = new URLSearchParams(q);
  if (q2.has("location_id")) q2.set("location_id", city.location_id);
  const path2 = path.replace(id, city.location_id);
  const resp = await apiGet(path2, q2);
  if (!resp.ok || !(resp.headers.get("content-type") || "").includes("json")) return resp;
  const body = await resp.json();
  if (body.meta) body.meta.warnings = [...(body.meta.warnings || []), `Datos de ${city.name}, a ${Math.round(city.km)} km de tu punto`];
  if (body.data && body.data.location && typeof body.data.location === "object") body.data.location = loc;
  return json(body, resp.status);
}

// ---------------------------------------------------------------- teselas
function tileBounds(z, x, y) {
  const o = 20037508.342789244, size = 2 * o / 2 ** z, minx = -o + x * size, maxy = o - y * size;
  return [minx, maxy - size, minx + size, maxy];
}
async function tile(layerId, z, x, y, q) {
  const st = await site();
  const layer = st.tiles.layers?.[layerId];
  if (!layer) return new Response(null, { status: 204 });
  let url;
  if (layer.frames) {
    const id = q.get("frame") || layer.last_frame;
    url = layer.frames[id];
    if (!url) return new Response(null, { status: 204 });
    url = url.replace("{z}", z).replace("{x}", x).replace("{y}", y);
  } else if (layer.kind === "wms") {
    const [a, b, c, d] = tileBounds(Number(z), Number(x), Number(y));
    const srs = layer.version === "1.3.0" ? "crs" : "srs";
    url = `${layer.url}${layer.url.includes("?") ? "&" : "?"}service=WMS&version=${layer.version}&request=GetMap`
      + `&layers=${layer.layers}&styles=&${srs}=EPSG:3857&bbox=${a},${b},${c},${d}&width=${layer.tile_size}`
      + `&height=${layer.tile_size}&format=${layer.format}&transparent=true`
      + (q.get("time") || layer.default_time ? `&time=${q.get("time") || layer.default_time}` : "");
  } else {
    url = layer.url.replace("{z}", z).replace("{x}", x).replace("{y}", y)
      .replace("{time}", q.get("time") || layer.default_time || "");
  }
  return Response.redirect(url, 302);
}

// ---------------------------------------------------------------- /v1
async function apiGet(path, q) {
  const st = await site();
  let m;
  if ((m = path.match(/^\/tiles\/([^/]+)\/(\d+)\/(\d+)\/(\d+)$/))) return tile(m[1], m[2], m[3], m[4], q);
  if (path === "/x/open-meteo/current" || path === "/geocode") {
    try {
      return json(path === "/geocode" ? await liveGeocode(q) : await liveCurrent(q));
    } catch (err) {
      return apiError(503, "SOURCE_UNAVAILABLE", `Open-Meteo no responde: ${err.message}`, { source: "open-meteo" });
    }
  }
  if (path === "/prefs") {
    const mine = await readLocal(PREFS_KEY, null);
    if (mine) return json(envelope(mine));
  }
  if ((path === "/digest" || path === "/nearby") && !q.has("location_id")) {
    const id = await selected();
    if (id) { q = new URLSearchParams(q); q.set("location_id", id); }
  }
  const locId = q.get("location_id") || (path.match(/\/(p-[a-z0-9]+)(?:\/|$)/) || [])[1];
  if (isPoint(locId)) return pointApi(path, q, locId);
  if (path === "/locations") {
    const hit = await exportedJson("/locations");
    const body = hit?.body || envelope([]);
    body.data = [...(await points()), ...(body.data || [])];
    return json(withStaticMeta(body, st));
  }
  const key = canonical(path, q, st.keys);
  let hit = await exportedJson(key);
  // Eventos y avisos: si esa combinación no se exportó, se filtra la lista completa
  if (!hit && path === "/events") hit = await exportedJson("/events");
  if (!hit && path === "/alerts") hit = await exportedJson("/alerts");
  if (!hit && path === "/events/timeline") hit = await exportedJson(canonical(path, new URLSearchParams({ bucket: q.get("bucket") || "day" }), st.keys));
  if (!hit) {
    return apiError(404, "NOT_EXPORTED", "Esto no está en la edición web (se exporta cada 30 minutos lo que usa la web).",
      { request: key });
  }
  if (!hit.body) {
    return new Response(await hit.resp.blob(), { status: hit.entry.s, headers: { "content-type": hit.entry.t,
      "cache-control": "public, max-age=1800" } });
  }
  let body = hit.body;
  if (hit.entry.s < 300) {
    if (path === "/events") body = filterEvents(body, q);
    else if (path === "/alerts") body = filterAlerts(body, q);
    else if (q.has("from") || q.has("to") || q.has("limit")) body = filterByTime(body, q);
  }
  return json(withStaticMeta(body, st), hit.entry.s);
}

async function api(request, path, q) {
  const method = request.method.toUpperCase();
  if (method === "GET" || method === "HEAD") return apiGet(path, q);
  // Escrituras que sí tienen sentido en el navegador del visitante
  if (path === "/locations" && method === "POST") return addPoint(await request.json().catch(() => ({})));
  const m = path.match(/^\/locations\/(p-[a-z0-9]+)$/);
  if (m && method === "DELETE") {
    await writeLocal(POINTS_KEY, (await points()).filter((p) => p.id !== m[1]));
    return json(envelope({ deleted: true, id: m[1] }));
  }
  if (m && (method === "PATCH" || method === "PUT")) {
    const patch = await request.json().catch(() => ({}));
    const list = (await points()).map((p) => (p.id === m[1] ? { ...p, ...patch, id: p.id } : p));
    await writeLocal(POINTS_KEY, list);
    return json(envelope(list.find((p) => p.id === m[1]) || null));
  }
  if (path === "/prefs" && method === "PUT") {
    const prefs = await request.json().catch(() => null);
    if (!prefs || typeof prefs !== "object") return apiError(400, "INVALID_PARAMETER", "Preferencias no válidas");
    await writeLocal(PREFS_KEY, prefs);
    return json(envelope(prefs));
  }
  return localOnly();
}

// ---------------------------------------------------------------- router
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;              // Open-Meteo, teselas…: red directa
  let path = url.pathname;
  const apiPrefix = path.startsWith(BASE + "v1/") ? BASE + "v1" : path.startsWith("/v1/") ? "/v1" : null;
  if (apiPrefix) {
    const p = path.slice(apiPrefix.length);
    if (/^\/plugins\/[^/]+\/web\//.test(p)) {                  // parte web de los plugins: ficheros reales
      event.respondWith(shell(new Request(BASE + "v1" + p)));
      return;
    }
    event.respondWith(api(event.request, p, url.searchParams).catch((err) =>
      apiError(500, "STATIC_ERROR", `Fallo en la edición web: ${err.message}`)));
    return;
  }
  if (!path.startsWith(BASE)) {                                 // rutas absolutas de la web (/js/…, /v2/…)
    event.respondWith(shell(new Request(BASE + path.slice(1) + url.search)));
    return;
  }
  const rest = path.slice(BASE.length);
  if (rest.startsWith("clasica/") && !rest.endsWith(".html") && rest !== "clasica/") {   // V1: recursos de la raíz
    event.respondWith(shell(new Request(BASE + rest.slice("clasica/".length) + url.search)));
    return;
  }
  if (event.request.method === "GET") event.respondWith(shell(event.request));
});

// Ficheros del sitio: primero la red (se actualiza cada 30 min) y, sin conexión, lo último guardado
async function shell(request) {
  try {
    const resp = await fetch(request);
    if (resp.ok && request.method === "GET") {
      const copy = resp.clone();
      caches.open(SHELL_CACHE).then((c) => c.put(request, copy));
    }
    return resp;
  } catch (err) {
    const hit = await caches.match(request);
    if (hit) return hit;
    throw err;
  }
}

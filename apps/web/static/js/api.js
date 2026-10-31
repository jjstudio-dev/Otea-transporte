// Cliente de la API propia (/v1). Ninguna key de proveedor llega nunca al navegador.
// Peticiones GET iguales en curso se comparten y se guardan unos segundos: varios bloques de una página
// piden a menudo lo mismo (/nearby, /plugins…). Las escrituras vacían esta caché.
const MICRO_CACHE_MS = 10000;
const recent = new Map();

export function api(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  if (method !== "GET") { recent.clear(); return request(path, options); }
  const hit = recent.get(path);
  if (hit && Date.now() - hit.at < MICRO_CACHE_MS) return hit.promise;
  const promise = request(path, options);
  recent.set(path, { at: Date.now(), promise });
  promise.catch(() => recent.delete(path));
  if (recent.size > 200) recent.delete(recent.keys().next().value);
  return promise;
}

async function request(path, options) {
  const resp = await fetch(`/v1${path}`, {
    ...options,
    headers: { "content-type": "application/json", ...(options.headers || {}) },
  });
  const body = await resp.json().catch(() => ({}));
  if (resp.status === 401 && !path.startsWith("/auth/")) {
    // Autenticación obligatoria: a la página de acceso y vuelta aquí después
    location.href = `login.html?next=${encodeURIComponent(location.pathname + location.search + location.hash)}`;
  }
  if (!resp.ok) {
    const err = new Error(body?.error?.message || `${resp.status} ${resp.statusText}`);
    err.code = body?.error?.code;
    err.status = resp.status;
    throw err;
  }
  return body;
}

export const qs = (params) =>
  "?" + Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");

export const store = {
  get(k, d = null) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* sin almacenamiento */ } },
};

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function toast(msg, ms = 4000) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), ms);
}

export const WMO = {
  0: "Despejado", 1: "Poco nuboso", 2: "Nubes y claros", 3: "Cubierto", 45: "Niebla", 48: "Niebla con escarcha",
  51: "Llovizna débil", 53: "Llovizna", 55: "Llovizna intensa", 56: "Llovizna helada", 57: "Llovizna helada intensa",
  61: "Lluvia débil", 63: "Lluvia", 65: "Lluvia intensa", 66: "Lluvia helada", 67: "Lluvia helada intensa",
  71: "Nieve débil", 73: "Nieve", 75: "Nieve intensa", 77: "Granos de nieve", 80: "Chubascos débiles",
  81: "Chubascos", 82: "Chubascos fuertes", 85: "Chubascos de nieve", 86: "Chubascos de nieve fuertes",
  95: "Tormenta", 96: "Tormenta con granizo", 99: "Tormenta con granizo fuerte",
};
export const compass = (d) => d == null ? "" : ["N", "NE", "E", "SE", "S", "SO", "O", "NO"][Math.round(d / 45) % 8];

// Ajustes → Apariencia → Hora: "utc" fuerza UTC en todas las fechas (lo fija prefs.js al cargar)
let forceUtc = false;
export const setTimeMode = (mode) => { forceUtc = mode === "utc"; };
export const fmtTime = (iso, tz, opts = { weekday: "short", hour: "2-digit", minute: "2-digit" }) => {
  try {
    return new Date(iso).toLocaleString("es-ES", { timeZone: forceUtc ? "UTC" : tz || undefined, ...opts })
      + (forceUtc && opts.hour ? " UTC" : "");
  } catch { return iso; }
};

export const MODEL_LABEL = {
  best_match: "Mejor (Open-Meteo)", ecmwf_ifs025: "ECMWF IFS", ecmwf_aifs025_single: "ECMWF AIFS (IA)",
  icon_eu: "ICON-EU", gfs_seamless: "GFS", meteofrance_arome_france_hd: "AROME HD 1,5 km",
  meteofrance_arpege_europe: "ARPEGE", ukmo_global_deterministic_10km: "UKMO", cams: "CAMS",
};

export const TYPE_LABEL = {
  earthquake: "Terremoto", fire: "Incendio", tropical_cyclone: "Ciclón tropical", storm: "Tormenta", flood: "Inundación",
  volcano: "Volcán", drought: "Sequía", dust: "Polvo / calima", ice: "Hielo / iceberg", landslide: "Deslizamiento",
  snow: "Nieve", temperature: "Temperatura extrema", manmade: "Origen humano", water: "Agua", other: "Otro",
  aircraft_emergency: "Avión en emergencia", gnss_interference: "Interferencia GPS", aircraft_loitering: "Avión dando vueltas",
  low_flight: "Vuelo bajo", road_incident: "Carretera",
};
export const typeLabel = (t) => TYPE_LABEL[t] || t;
// Variables que no tiene sentido graficar como serie histórica
export const HIDDEN_VARS = new Set(["is_day", "weather_code", "wind_direction_10m"]);

export const VAR_LABEL = {
  apparent_temperature: "Sensación térmica (°C)",
  temperature_2m: "Temperatura (°C)", temperature_2m_max: "Máxima diaria (°C)", temperature_2m_min: "Mínima diaria (°C)",
  temperature_2m_mean: "Media diaria (°C)", precipitation: "Precipitación (mm)", precipitation_sum: "Precipitación diaria (mm)",
  relative_humidity_2m: "Humedad (%)", wind_speed_10m: "Viento (m/s)", wind_gusts_10m: "Rachas (m/s)",
  wind_gusts_10m_max: "Racha máx. diaria (m/s)", pressure_msl: "Presión (hPa)", cloud_cover: "Nubosidad (%)",
  snowfall_sum: "Nieve diaria (cm)", cape: "CAPE (J/kg)", european_aqi: "Índice calidad aire (UE)",
  pm2_5: "PM2.5 (µg/m³)", pm10: "PM10 (µg/m³)", dust: "Polvo (µg/m³)", uv_index: "Índice UV",
  grass_pollen: "Polen gramíneas", olive_pollen: "Polen olivo", birch_pollen: "Polen abedul",
};

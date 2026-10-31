// Preferencias de la instancia (/v1/prefs): diseño de cada página, bloques del Panel y unidades.
// Se cargan una vez al arrancar; los formatos de unidades son síncronos y usan la copia en memoria.
import { api, setTimeMode } from "./api.js";

const DEFAULTS = {
  version: 1, pages: {},
  panel: { nearby_enabled: true, nearby_max: 6, nearby_min_level: "yellow", world_enabled: true,
           digest_enabled: true, digest_time: "08:00" },
  display: { temperature: "c", wind: "kmh", time: "local", density: "comfortable" },
};
let current = structuredClone(DEFAULTS);
let loaded = null;

export const SIZES = { s: 4, m: 6, l: 12 };
export const SIZE_LABEL = { s: "Pequeño", m: "Mediano", l: "Ancho completo" };

export function loadPrefs() {
  loaded ||= api("/prefs").then((r) => { current = { ...structuredClone(DEFAULTS), ...r.data }; return current; })
    .catch(() => current)            // sin permiso o sin API: valores por defecto, la web sigue funcionando
    .then((p) => { setTimeMode(p.display.time); document.documentElement.dataset.density = p.display.density; return p; });
  return loaded;
}

export const prefs = () => current;

/** Cambia las preferencias con `fn(copia)` y las guarda. Devuelve las guardadas. */
export async function updatePrefs(fn) {
  const next = structuredClone(current);
  fn(next);
  const saved = (await api("/prefs", { method: "PUT", body: JSON.stringify(next) })).data;
  current = saved;
  setTimeMode(saved.display.time);
  document.documentElement.dataset.density = saved.display.density;
  return saved;
}

export const pagePrefs = (page) => current.pages[page] || { order: [], hidden: [], size: {} };

/** Widgets de una página en el orden guardado (los nuevos, detrás, por su `order`), con su span. */
export function layout(widgets, page, { includeHidden = false } = {}) {
  const p = pagePrefs(page);
  const pos = (w) => { const i = p.order.indexOf(w.id); return i < 0 ? 1e6 + (w.order ?? 50) : i; };
  return [...widgets].sort((a, b) => pos(a) - pos(b))
    .filter((w) => includeHidden || !p.hidden.includes(w.id))
    .map((w) => ({ ...w, hidden: p.hidden.includes(w.id), size: p.size[w.id] || null,
                   span: p.size[w.id] ? SIZES[p.size[w.id]] : (w.span || 6) }));
}

// ---------------------------------------------------------------- unidades
export const tempUnit = () => (current.display.temperature === "f" ? "°F" : "°C");
export const windUnit = () => ({ kmh: "km/h", ms: "m/s", kn: "nudos" })[current.display.wind];
/** °C del API → unidad elegida (número, sin redondear). */
export const toTemp = (c) => (c == null ? null : current.display.temperature === "f" ? c * 9 / 5 + 32 : c);
/** m/s del API → unidad elegida. */
export const toWind = (ms) => (ms == null ? null : ms * ({ kmh: 3.6, ms: 1, kn: 1.943844 })[current.display.wind]);
export const fmtTemp = (c, digits = 0) => (c == null ? "–" : toTemp(c).toFixed(digits));
export const fmtWind = (ms) => (ms == null ? "–" : toWind(ms).toFixed(current.display.wind === "ms" ? 1 : 0));

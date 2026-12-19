// Parte web de aeropuertos (webApi 1): aeropuertos de España con su METAR, coloreados por categoría de vuelo.
import { definePlugin } from "/js/plugins.js";

const COLORS = { VFR: "#30d158", MVFR: "#0a84ff", IFR: "#ff453a", LIFR: "#bf5af2", none: "#8e8e93" };
const CATEGORY = { VFR: "vuelo visual", MVFR: "visual marginal", IFR: "instrumentos", LIFR: "instrumentos con mínimos" };

function airportIcon(color) {
  return () => {
    const c = document.createElement("canvas"); c.width = c.height = 28;
    const g = c.getContext("2d"); g.fillStyle = color; g.strokeStyle = "#000"; g.lineWidth = 1.5;
    g.beginPath(); g.arc(14, 14, 10, 0, 7); g.fill(); g.stroke();
    g.fillStyle = "#fff"; g.fillRect(12.5, 6, 3, 16); g.fillRect(6, 12.5, 16, 3);
    return c;
  };
}

const kmh = (ms) => (ms == null ? "–" : `${Math.round(ms * 3.6)} km/h`);
const km = (m) => (m == null ? "–" : m >= 9999 ? "10 km o más" : `${(m / 1000).toFixed(1)} km`);

function showAirport(a, { esc, compass, ui }) {
  const m = a.metar;
  ui.show(`<b>${esc(a.name)}</b> <small>${esc(a.icao)}${a.iata ? " · " + esc(a.iata) : ""}</small>
    ${m?.category ? ` <span class="pill">${esc(m.category)} · ${esc(CATEGORY[m.category] || "")}</span>` : ""}
    <dl class="kv"><dt>Ciudad</dt><dd>${esc(a.city || "–")}</dd><dt>Altitud</dt><dd>${a.elevation_m ?? "–"} m</dd>
    ${m ? `<dt>Viento</dt><dd>${m.wind_dir_deg != null ? Math.round(m.wind_dir_deg) + "° " + esc(compass(m.wind_dir_deg)) : "variable"} · ${kmh(m.wind_ms)}${m.gust_ms ? " (rachas " + kmh(m.gust_ms) + ")" : ""}</dd>
    <dt>Visibilidad</dt><dd>${km(m.visibility_m)}</dd><dt>Temperatura</dt><dd>${m.temp_c ?? "–"} °C (rocío ${m.dewpoint_c ?? "–"} °C)</dd>
    <dt>Presión</dt><dd>${m.pressure_hpa ?? "–"} hPa</dd><dt>Observado</dt><dd>${esc(m.observed_at.slice(11, 16))} UTC</dd>
    </dl><small class="muted">${esc(m.raw || "")}</small>` : `</dl><div class="muted">Sin METAR reciente.</div>`}`);
}

export default definePlugin({
  id: "aeropuertos",
  webApi: 1,
  icons: Object.fromEntries(Object.entries(COLORS).map(([k, c]) => [`airport-${k}`, airportIcon(c)])),
  overlays: [{
    id: "metar",
    label: "Aeropuertos y METAR (España)",
    defaultOn: false,
    refreshMs: 600000,
    attribution: "OurAirports · NOAA Aviation Weather Center",
    load: async ({ api }) => (await api("/x/aeropuertos")).data.items,
    mark: (a) => ({ id: a.icao, lon: a.lon, lat: a.lat, icon: `airport-${a.metar?.category || "none"}`, label: a.iata || a.icao }),
    pick: showAirport,
    status: (items) => `${items.length} aeropuertos · ${items.filter((a) => ["IFR", "LIFR"].includes(a.metar?.category)).length} en instrumentos`,
  }],
});

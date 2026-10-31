// Parte web de ndbc (webApi 1): boyas de NOAA con el oleaje medido, orientadas a su rumbo.
import { definePlugin } from "/js/plugins.js";

const m = (v) => (v == null ? "–" : `${v.toFixed(1)} m`);
const STATUS = { fresh: "reciente", stale: "antigua" };
const color = (h) => (h >= 4 ? "#ff453a" : h >= 2 ? "#ff9f0a" : h >= 1 ? "#f2d64b" : "#0a84ff");

/** Flecha de boya: apunta hacia donde avanza el oleaje; el mapa la gira con el rumbo. */
function buoyArrow() {
  const c = document.createElement("canvas"); c.width = c.height = 32;
  const g = c.getContext("2d"); g.translate(16, 16); g.fillStyle = "#ff9f0a"; g.strokeStyle = "#000"; g.lineWidth = 1.4;
  g.beginPath(); g.moveTo(0, -14); g.lineTo(8, 0); g.lineTo(3, 0); g.lineTo(3, 12); g.lineTo(-3, 12); g.lineTo(-3, 0); g.lineTo(-8, 0);
  g.closePath(); g.fill(); g.stroke();
  g.beginPath(); g.arc(0, 8, 3, 0, 7); g.fillStyle = "#fff"; g.fill();
  return c;
}

export default definePlugin({
  id: "ndbc",
  webApi: 1,
  icons: { "buoy-arrow": buoyArrow },
  overlays: [{
    id: "boyas", label: "Boyas: oleaje medido (NOAA NDBC)", defaultOn: false,
    refreshMs: 30 * 60000, attribution: "NOAA NDBC",
    load: async ({ api }) => (await api("/x/ndbc/boyas")).data.buoys,
    // MWD es de dónde viene el oleaje: la flecha apunta hacia donde va. Sin rumbo, un punto con el color de la altura
    mark: (b) => (b.wave_direction == null
      ? { id: b.id, lat: b.lat, lon: b.lon, color: b.status === "fresh" ? color(b.wave_height) : "#8e8e93", size: 7,
          label: `${b.id} · ${m(b.wave_height)}`, labelMaxDistance: 2e5 }
      : { id: b.id, lat: b.lat, lon: b.lon, icon: "buoy-arrow", rotation: (b.wave_direction + 180) % 360,
          scale: 0.45 + Math.min(b.wave_height, 6) / 10, label: `${b.id} · ${m(b.wave_height)}`, labelMaxDistance: 2e5 }),
    pick: (b, { ui, esc, compass, fmtTime }) => ui.show(`<b>Boya ${esc(b.id)}</b> <span class="muted">${esc(STATUS[b.status])}</span>
      <dl class="kv"><dt>Ola</dt><dd>${m(b.wave_height)} · ${b.wave_period == null ? "–" : `${Math.round(b.wave_period)} s`}</dd>
      <dt>Viene del</dt><dd>${b.wave_direction == null ? "sin dirección" : `${esc(compass(b.wave_direction))} (${Math.round(b.wave_direction)}°)`}</dd>
      <dt>Viento</dt><dd>${b.wind_speed == null ? "–" : `${(b.wind_speed * 1.944).toFixed(0)} nudos`}${b.wind_direction == null ? "" : ` del ${esc(compass(b.wind_direction))}`}</dd>
      <dt>Agua</dt><dd>${b.water_temperature == null ? "–" : `${b.water_temperature.toFixed(1)} °C`}</dd>
      <dt>Medición</dt><dd>${esc(fmtTime(b.observed_at, "UTC"))} UTC</dd></dl>
      <a href="${esc(b.url)}" target="_blank" rel="noopener noreferrer">Dato original</a><br><small>Medida. No apto para navegación.</small>`),
    status: (rows) => (rows.length ? `${rows.length} boyas · ${rows.filter((b) => b.status === "fresh").length} recientes` : null),
  }],
});

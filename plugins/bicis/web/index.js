// Parte web de bicis (webApi 1): estaciones de bici compartida con bicis y huecos libres.
import { definePlugin } from "/js/plugins.js";

const COLORS = { dot: "#4cc2ff", ok: "#30d158", low: "#ff9f0a", empty: "#ff453a", off: "#8e8e93" };

function bikeIcon(color) {
  return () => {
    const c = document.createElement("canvas"); c.width = c.height = 24;
    const g = c.getContext("2d"); g.fillStyle = color; g.strokeStyle = "#000"; g.lineWidth = 1.5;
    g.beginPath(); g.arc(12, 12, 8, 0, 7); g.fill(); g.stroke();
    g.strokeStyle = "#fff"; g.lineWidth = 1.6;
    g.beginPath(); g.arc(8.5, 14, 2.4, 0, 7); g.arc(15.5, 14, 2.4, 0, 7); g.moveTo(8.5, 14); g.lineTo(12, 9); g.lineTo(15.5, 14); g.stroke();
    return c;
  };
}

function state(s) {
  if (!("bikes" in s)) return "dot";                  // solo posición (copia estática): sin bicis libres
  if (!s.online) return "off";
  if (s.bikes == null) return "off";
  return s.bikes === 0 ? "empty" : s.bikes <= 2 ? "low" : "ok";
}

function showStation(s, { esc, ui }) {
  if (!("bikes" in s)) {
    ui.show(`<b>${esc(s.name)}</b> <small>${esc(s.city)}</small>
      <small class="muted">Punto de bici compartida. Las bicis libres solo se ven en una instalación propia de Otea.<br>Datos abiertos del operador, agregados por CityBikes.</small>`);
    return;
  }
  ui.show(`<b>${esc(s.name)}</b> <small>${esc(s.city)}</small>${s.online ? "" : ` <span class="pill">fuera de servicio</span>`}
    <dl class="kv"><dt>Bicis libres</dt><dd>${s.bikes ?? "–"}</dd><dt>Huecos libres</dt><dd>${s.free_slots ?? "–"}</dd>
    <dt>Capacidad</dt><dd>${s.slots ?? "–"}</dd><dt>Medido</dt><dd>${esc((s.updated_at || "–").slice(11, 16))} UTC</dd></dl>
    <small class="muted">Datos abiertos del operador, agregados por CityBikes.</small>`);
}

export default definePlugin({
  id: "bicis",
  webApi: 1,
  icons: Object.fromEntries(Object.entries(COLORS).map(([k, c]) => [`bike-${k}`, bikeIcon(c)])),
  overlays: [{
    id: "estaciones",
    label: "Bicis compartidas (España)",
    defaultOn: false,
    refreshMs: 120000,
    attribution: "CityBikes y operadores de cada red",
    // Con servidor propio: bicis y huecos libres. En la copia estática esa ruta no existe y se cae a los puntos.
    load: async ({ api }) => {
      try { return (await api("/x/bicis/estaciones")).data.items; }
      catch { return (await api("/x/bicis/puntos")).data.items; }
    },
    mark: (s) => ({ id: s.id, lon: s.lon, lat: s.lat, icon: `bike-${state(s)}`, label: "bikes" in s ? (s.bikes == null ? s.name : String(s.bikes)) : "" }),
    pick: showStation,
    status: (items) => "bikes" in (items[0] || {}) ? `${items.length} estaciones · ${items.filter((s) => s.bikes === 0).length} sin bicis` : `${items.length} puntos de bici`,
  }],
});

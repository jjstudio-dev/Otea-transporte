// Parte web de ais (webApi 1): barcos en vivo en el mapa (AIS vía AISStream).
import { definePlugin } from "/js/plugins.js";

function shipIcon(color) {
  return () => {
    const c = document.createElement("canvas"); c.width = c.height = 28;
    const g = c.getContext("2d"); g.translate(14, 14); g.fillStyle = color; g.strokeStyle = "#000"; g.lineWidth = 1.5;
    g.beginPath(); g.moveTo(0, -12); g.lineTo(6, -3); g.lineTo(6, 9); g.lineTo(-6, 9); g.lineTo(-6, -3); g.closePath(); g.fill(); g.stroke();
    return c;
  };
}

const COLORS = { carga: "#0a84ff", petrolero: "#ff9f0a", pasaje: "#30d158", pesquero: "#ffd60a", militar: "#ff453a",
  recreo: "#bf5af2", remolcador: "#64d2ff", servicio: "#ac8e68", "alta velocidad": "#5e5ce6", otro: "#8e8e93", none: "#8e8e93" };

function showVessel(v, { esc, compass, ui }) {
  ui.show(`<b>${esc(v.label)}</b> <small>MMSI ${esc(v.id)}</small>${v.military ? ` <span class="pill">militar</span>` : ""}
    <dl class="kv"><dt>Tipo</dt><dd>${esc(v.ship_type || "–")}</dd><dt>Destino</dt><dd>${esc(v.destination || "–")}</dd>
    <dt>Velocidad</dt><dd>${v.speed_ms != null ? (v.speed_ms * 1.944).toFixed(1) + " nudos" : "–"}</dd>
    <dt>Rumbo</dt><dd>${v.heading_deg != null ? Math.round(v.heading_deg) + "° " + esc(compass(v.heading_deg)) : "–"}</dd></dl>
    <small class="muted">Datos AIS de AISStream; la cobertura depende de las estaciones receptoras.</small>`);
}

export default definePlugin({
  id: "ais",
  webApi: 1,
  icons: Object.fromEntries(Object.entries(COLORS).map(([k, c]) => [`ship-${k}`, shipIcon(c)])),
  overlays: [{
    id: "barcos",
    label: "Barcos en vivo (AIS)",
    defaultOn: false,
    refreshMs: 60000,
    attribution: "AISStream",
    load: async ({ api }) => (await api("/tracks?type=vessel")).data.items,
    mark: (v) => ({ id: v.id, lon: v.lon, lat: v.lat, icon: `ship-${v.ship_type || "none"}`, rotation: v.heading_deg || 0,
                    speed_ms: v.speed_ms, label: v.label }),
    pick: showVessel,
    status: (items) => `${items.length} barcos`,
  }],
});

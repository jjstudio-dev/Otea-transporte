// Parte web de opensky (webApi 1): aviones de OpenSky Network en el mapa, como complemento de adsb.lol.
import { definePlugin } from "/js/plugins.js";

function planeIcon(color) {
  return () => {
    const c = document.createElement("canvas"); c.width = c.height = 32;
    const g = c.getContext("2d"); g.translate(16, 16); g.fillStyle = color; g.strokeStyle = "#000"; g.lineWidth = 1.5;
    g.beginPath(); g.moveTo(0, -14); g.lineTo(4, -2); g.lineTo(13, 4); g.lineTo(13, 7); g.lineTo(3, 4); g.lineTo(2, 11);
    g.lineTo(6, 14); g.lineTo(-6, 14); g.lineTo(-2, 11); g.lineTo(-3, 4); g.lineTo(-13, 7); g.lineTo(-13, 4); g.lineTo(-4, -2);
    g.closePath(); g.fill(); g.stroke(); return c;
  };
}

function showAircraft(a, { esc, compass, ui }) {
  ui.show(`<b>${esc(a.label)}</b> <small>${esc(a.country || "")}</small>${a.on_ground ? ` <span class="pill">en tierra</span>` : ""}
    <dl class="kv"><dt>Altitud</dt><dd>${a.alt_m != null ? Math.round(a.alt_m).toLocaleString("es-ES") + " m" : "–"}</dd>
    <dt>Velocidad</dt><dd>${a.speed_ms != null ? Math.round(a.speed_ms * 3.6) + " km/h" : "–"}</dd>
    <dt>Rumbo</dt><dd>${a.heading_deg != null ? Math.round(a.heading_deg) + "° " + esc(compass(a.heading_deg)) : "–"}</dd>
    <dt>Velocidad vertical</dt><dd>${a.vertical_rate_ms != null ? a.vertical_rate_ms.toFixed(1) + " m/s" : "–"}</dd>
    <dt>Squawk</dt><dd>${esc(a.squawk || "–")}</dd><dt>Categoría</dt><dd>${esc(a.category || "–")}</dd>
    <dt>ICAO</dt><dd>${esc(a.id)}</dd></dl><small class="muted">The OpenSky Network. Cupo limitado: se actualiza cada pocos minutos.</small>`);
}

export default definePlugin({
  id: "opensky",
  webApi: 1,
  icons: { "plane-opensky": planeIcon("#64d2ff") },
  overlays: [{
    id: "aircraft",
    label: "Aviones (OpenSky)",
    defaultOn: false,
    refreshMs: 120000,
    attribution: "The OpenSky Network",
    load: async ({ api }) => (await api("/x/opensky/aircraft")).data.items.filter((a) => !a.on_ground),
    mark: (a) => ({ id: `os-${a.id}`, lon: a.lon, lat: a.lat, alt_m: a.alt_m || 0, icon: "plane-opensky", rotation: a.heading_deg || 0,
                    speed_ms: a.speed_ms, label: a.label }),
    pick: showAircraft,
    status: (items) => `${items.length} aviones`,
  }],
});

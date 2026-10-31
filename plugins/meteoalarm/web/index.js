// Parte web de meteoalarm (webApi 1): widget de avisos oficiales vigentes en el Panel y capa de avisos por zonas.
// Las zonas EMMA_ID de España (zonas_emma_es.json) son las de MeteoAlarm (EUMETNET), términos equivalentes a CC BY 4.0.
import { definePlugin } from "/js/plugins.js";

const COLOR = { red: "#d7191c", orange: "#fd8d3c", yellow: "#fed976", green: "#78c679" };
const LEVEL = { red: "rojo", orange: "naranja", yellow: "amarillo", green: "verde" };
const RANK = { green: 1, yellow: 2, orange: 3, red: 4 };
let zones = null;     // {EMMA_ID: {name, rings}} — se cargan una vez (≈ 0,5 MB)
async function loadZones() {
  zones ||= fetch(new URL("./zonas_emma_es.json", import.meta.url)).then((r) => r.json()).then((fc) =>
    Object.fromEntries(fc.features.map((f) => [f.properties.code, { name: f.properties.name,
      rings: f.geometry.type === "Polygon" ? [f.geometry.coordinates[0]] : f.geometry.coordinates.map((p) => p[0]) }])));
  return zones;
}
const center = (ring) => { const xs = ring.map((c) => c[0]), ys = ring.map((c) => c[1]);
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2]; };
// Punto dentro de un anillo [[lon, lat], …] (ray casting)
const inside = (lon, lat, ring) => {
  let ok = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) ok = !ok;
  }
  return ok;
};
const when = (iso) => (iso ? new Date(iso).toLocaleString("es-ES", { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "—");

export default definePlugin({
  id: "meteoalarm",
  webApi: 1,
  overlays: [{
    id: "zones", label: "Avisos oficiales por zonas (AEMET)", defaultOn: true, refreshMs: 10 * 60000,
    attribution: "EUMETNET – MeteoAlarm · AEMET",
    async load({ api, qs }) {
      const [z, { alerts }] = await Promise.all([loadZones(), api(`/alerts${qs({ min_severity: "minor" })}`).then((r) => r.data)]);
      const byZone = {};
      for (const a of alerts) for (const area of a.areas || []) {
        const code = area.geocodes?.EMMA_ID;
        if (!code || !z[code] || !RANK[a.level] || a.level === "green") continue;
        const cur = (byZone[code] ||= { code, name: z[code].name, rings: z[code].rings, level: a.level, alerts: [] });
        if (RANK[a.level] > RANK[cur.level]) cur.level = a.level;
        cur.alerts.push(a);
      }
      return Object.values(byZone).sort((x, y) => RANK[x.level] - RANK[y.level]);   // las rojas, encima
    },
    mark: (zone) => { const [lon, lat] = center(zone.rings[0]); return { lon, lat, color: COLOR[zone.level], size: 5,
      label: null }; },
    shapes: (list) => list.flatMap((zone) => zone.rings.map((ring) => ({ type: "polygon", coords: ring,
      color: COLOR[zone.level], fill: zone.level === "red" ? 0.5 : 0.4, width: 1.5 }))),
    pick: (zone, { ui, esc }) => ui.show(`<b>${esc(zone.name)}</b> <span class="muted">${esc(zone.code)}</span>
      <ul class="list">${zone.alerts.map((a) => `<li><span style="color:${COLOR[a.level] || "#999"}">●</span> ${esc(a.event)}
        <span class="muted">${when(a.onset)} → ${when(a.expires)}</span>${a.description ? `<br><small>${esc(a.description)}</small>` : ""}</li>`).join("")}</ul>
      <small>Fuente: ${esc(zone.alerts[0]?.sender || "AEMET")}. Consulta siempre el aviso oficial.</small>`),
    status: (list) => (list.length ? `${list.length} zonas con aviso` : null),
  }],
  widgets: [{
    id: "zone",
    title: "Avisos en tu zona",
    category: "riesgos",
    span: 6,
    order: 10,
    pages: ["riesgos", "ficha"],
    async render(el, { api, qs, esc, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      const z = await loadZones();
      const code = Object.keys(z).find((c) => z[c].rings.some((r) => inside(location.lon, location.lat, r)));
      if (!code) { el.innerHTML = `<div class="empty">${esc(location.name)} no cae en ninguna zona de aviso de España.</div>`; return; }
      const { alerts } = (await api(`/alerts${qs({ geocode: code })}`)).data;
      const list = alerts.filter((a) => a.level !== "green");
      el.innerHTML = `<div class="muted">Zona ${esc(code)} · ${esc(z[code].name)}</div>
        ${list.length ? `<ul class="list">${list.map((a) => `<li><span style="color:${COLOR[a.level] || "#999"}" aria-hidden="true">●</span>
          <b>${esc(a.event)}</b> <span class="muted">${esc(LEVEL[a.level] || a.severity)} · ${when(a.onset)} → ${when(a.expires)}</span>
          ${a.description ? `<br><small>${esc(a.description)}</small>` : ""}</li>`).join("")}</ul>`
          : `<div class="empty ok">Sin avisos vigentes en tu zona.</div>`}
        <div class="attr">AEMET (vía MeteoAlarm, EUMETNET). Consulta siempre el aviso oficial.</div>`;
    },
  }, {
    id: "alerts",
    title: "Avisos oficiales (AEMET / Meteoalarm)",
    category: "riesgos",
    span: 6,
    order: 20,
    async render(el, { api, qs, esc }) {
      const { alerts, summary } = (await api(`/alerts${qs({ sources: "meteoalarm", min_severity: "moderate" })}`)).data;
      if (!alerts.length) { el.innerHTML = `<div class="empty">Sin avisos amarillos o superiores vigentes.</div>`; return; }
      const counts = ["red", "orange", "yellow"].filter((l) => summary.by_level[l])
        .map((l) => `<span style="color:${COLOR[l]}">●</span> ${summary.by_level[l]} ${LEVEL[l]}`).join(" · ");
      const rows = alerts.slice(0, 12).map((a) => `
        <li><span style="color:${COLOR[a.level] || "#999"}">●</span>
          <b>${esc(a.areas.map((z) => z.name).join(", "))}</b> — ${esc(a.event)}
          <span class="muted">${when(a.onset)} → ${when(a.expires)}</span></li>`).join("");
      el.innerHTML = `<div>${counts}</div><ul class="list">${rows}</ul>
        ${alerts.length > 12 ? `<div class="muted">y ${alerts.length - 12} más</div>` : ""}
        <div class="attr">MeteoAlarm (EUMETNET) · AEMET. Consulta siempre la fuente oficial.</div>`;
    },
  }],
});

// «Servicios cercanos» de la ficha de ciudad (city-info) para las páginas de emergencia: cada sitio con su teléfono,
// dónde está exactamente y cómo llegar. Lo comparten la página de emergencia clásica y la de la V2.
import { esc } from "./api.js";

const km = (m) => (m < 1000 ? `${m} m` : `${(m / 1000).toFixed(1)} km`);
const tel = (p) => `<a href="tel:${esc(p.replace(/[^\d+]/g, ""))}">${esc(p)}</a>`;
const SINGULAR = { defibrillator: "Desfibrilador", assembly_point: "Punto de reunión" };
// Sin teléfono en OSM y sin uno nacional que valga (farmacias, gasolineras): se dice claro en vez de callar
const NO_PHONE = new Set(["pharmacy", "fuel"]);

function item(key, s, n) {
  // Los puntos de reunión suelen llamarse solo «10» o «4»: así se entiende que es uno de los puntos
  const title = /^\d+$/.test(n.name || "") && SINGULAR[key] ? `${SINGULAR[key]} ${n.name}` : n.name || SINGULAR[key] || "Sin nombre";
  const route = `https://www.openstreetmap.org/?mlat=${n.lat}&amp;mlon=${n.lon}#map=18/${n.lat}/${n.lon}`;
  const phone = n.phone ? tel(n.phone)
    : s.fallback_phone ? `${tel(s.fallback_phone.number)} <span class="muted">${esc(s.fallback_phone.label)} · general, no consta el del centro</span>`
    : NO_PHONE.has(key) ? `<span class="muted">no registrado en OpenStreetMap</span>` : "";
  const lines = [
    n.where ? `<b>${key === "defibrillator" ? "Dónde está" : "Detalle"}:</b> ${esc(n.where)}` : "",
    n.address ? `<b>Dirección:</b> ${esc(n.address)}` : "",
    key === "defibrillator" && !n.where && !n.address
      ? `<span class="muted">Sin detalle en OpenStreetMap: está en el punto del mapa, a ${km(n.distance_m)}. Al llamar al 112 te dicen cómo localizarlo.</span>` : "",
    n.operator && n.operator !== n.name ? `<span class="muted">${esc(n.operator)}</span>` : "",
    n.opening_hours ? `<span class="muted">Horario: ${esc(n.opening_hours)}</span>` : "",
    phone ? `<b>Tel.:</b> ${phone}` : "",
    n.website ? `<a href="${esc(n.website)}" target="_blank" rel="noopener">Web</a>` : "",
  ].filter(Boolean);
  return `<li><b>${esc(title)}</b> <span class="muted">${km(n.distance_m)}</span>
    ${n.emergency ? `<span class="pill">urgencias</span>` : ""}${n.access ? ` <span class="pill">${esc(n.access)}</span>` : ""}
    ${lines.map((l) => `<br>${l}`).join("")}
    <br><a href="${route}" target="_blank" rel="noopener">Cómo llegar</a></li>`;
}

/** HTML de los servicios (`services` = objeto clave → categoría de la ficha). Vacío si no hay ninguno. */
export function servicesHtml(services) {
  const found = Object.entries(services || {}).filter(([, s]) => s.nearest?.length);
  return found.map(([key, s]) => `<div><h3 class="sub">${esc(s.label)}</h3>
    ${s.help ? `<p class="attr">${esc(s.help)}</p>` : ""}
    <ul class="list">${s.nearest.slice(0, 3).map((n) => item(key, s, n)).join("")}</ul></div>`).join("");
}

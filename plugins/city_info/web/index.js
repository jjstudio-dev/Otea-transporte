// Parte web de city-info (webApi 1): ficha de la ubicación y servicios cercanos para emergencias.
import { definePlugin } from "/js/plugins.js";

const km = (m) => (m < 1000 ? `${m} m` : `${(m / 1000).toFixed(1)} km`);
const num = (n) => (n == null ? "–" : Number(n).toLocaleString("es-ES"));

export default definePlugin({
  id: "city-info",
  webApi: 1,
  widgets: [{
    id: "sheet",
    title: "Ficha de la ubicación",
    category: "ciudad",
    span: 12,
    order: 5,
    pages: ["ficha"],
    async render(el, { api, esc, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      const d = (await api(`/x/city-info/${encodeURIComponent(location.id)}`)).data;
      if (d.status === "pending") {
        el.innerHTML = `<div class="empty">Preparando la ficha (OpenStreetMap tarda hasta un minuto). Vuelve en un rato.</div>`;
        return;
      }
      const p = d.place || {};
      const wp = d.wikipedia || {};
      const cr = p.image_credit || {};
      const img = p.image_file ? `<figure class="sheet-img"><img src="/v1/x/city-info/${encodeURIComponent(location.id)}/image"
        alt="Foto de ${esc(p.name || location.name)}" loading="lazy"><figcaption><a href="${esc(cr.page || "#")}" target="_blank"
        rel="noopener">${esc(cr.author || "Autor desconocido")}</a> · ${cr.license_url ? `<a href="${esc(cr.license_url)}" target="_blank"
        rel="noopener">${esc(cr.license || "licencia")}</a>` : esc(cr.license || "")}</figcaption></figure>` : "";
      const facts = [["Población", p.population != null ? `${num(p.population)}${p.population_date ? ` (${esc(String(p.population_date).slice(0, 4))})` : ""}` : null],
        ["Altitud", p.elevation_m != null ? `${num(Math.round(p.elevation_m))} m` : null],
        ["Superficie", p.area_km2 != null ? `${num(p.area_km2)} km²` : null],
        ["Provincia", p.province], ["Región", p.region]].filter(([, v]) => v);
      const services = Object.values(d.services || {});
      const warn = Object.keys(d.errors || {}).length
        ? `<div class="warn">Ficha incompleta (${esc(Object.keys(d.errors).join(", "))}); se reintenta mañana.</div>` : "";
      el.innerHTML = `<div class="sheet">${img}<div>
          <h3>${esc(p.name || location.name)}</h3><div class="muted">${esc(p.description || wp.description || "")}</div>
          <dl class="kv">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl>
          ${wp.extract ? `<p>${esc(wp.extract)}</p>` : ""}
          <p>${wp.url ? `<a href="${esc(wp.url)}" target="_blank" rel="noopener">Wikipedia</a>` : ""}
            ${p.website ? ` · <a href="${esc(p.website)}" target="_blank" rel="noopener">Web oficial</a>` : ""}</p></div></div>
        ${services.length ? `<h3>Servicios cercanos</h3><div class="scroll"><table aria-label="Servicios cercanos">
          <thead><tr><th>Servicio</th><th>En el radio</th><th>Los más cercanos</th></tr></thead><tbody>
          ${services.map((s) => `<tr><td>${esc(s.label)}</td><td>${s.count} <span class="muted">(${km(s.radius_m)})</span></td>
            <td>${s.help ? `<small class="muted">${esc(s.help)}</small><br>` : ""}${s.nearest.map((n) => {
              const phone = n.phone || s.fallback_phone?.number;
              const extra = [n.where, n.address, phone ? `tel. ${phone}${n.phone ? "" : " (general)"}` : null].filter(Boolean);
              return `${esc(n.name || "sin nombre")} <span class="muted">${km(n.distance_m)}</span>${n.emergency ? ' <span class="pill">urgencias</span>' : ""}`
                + (extra.length ? `<br><small class="muted">${extra.map(esc).join(" · ")}</small>` : "");
            }).join("<br>") || "–"}</td></tr>`).join("")}
          </tbody></table></div>` : ""}
        ${warn}<div class="attr">© OpenStreetMap (ODbL) · Wikidata (CC0) · Wikipedia (CC BY-SA 4.0) · foto de Wikimedia Commons.
          Los datos de OSM los mantienen voluntarios: comprueba lo importante.</div>`;
    },
  }],
});

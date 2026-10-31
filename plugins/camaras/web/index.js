// Parte web de camaras (webApi 1): todas las cámaras públicas (tráfico, meteo, puertos, playas, ciudades) cerca de la
// ubicación y en el mapa. Las de solo enlace (Turisme CV, OpenStreetMap, AVAMET, Valencia…) no tienen imagen: se
// enlaza a la página de quien las emite.
import { definePlugin } from "/js/plugins.js";

/** Hora de la imagen si el proveedor la da; si no, se dice que no la hay. */
const stampText = (c) => (c.observed_at ? `imagen de las ${new Date(c.observed_at).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}`
  : "el proveedor no indica la hora de la imagen");

/** Destino de una cámara de solo enlace: su imagen si la hay, si no el visor del organismo. */
const linkOf = (c) => c.image_url || c.link;

const img = (c, stamp) => `/v1/x/camaras/${encodeURIComponent(c.id)}/imagen?t=${stamp}`;
const CAM_ICON = `<svg class="i" aria-hidden="true"><use href="icons/sprite.svg#camaras"/></svg>`;
const CATEGORY = { puerto: "Puerto", playa: "Playa", aeropuerto: "Aeropuerto", ciudad: "Ciudad", tiempo: "Estación del tiempo", montaña: "Montaña", otra: "Otra" };
const COLOR = { puerto: "#0369a1", playa: "#d97706", aeropuerto: "#0f766e", ciudad: "#7c3aed", tiempo: "#0e7490", montaña: "#15803d", otra: "#475569" };
const kmText = (c) => (c.distance_km < 1 ? "a menos de 1 km" : `a ${Math.round(c.distance_km)} km`);

/** Etiqueta pequeña: tipo de cámara y, si procede, que su posición es la del municipio. */
const tag = (c, esc) => [CATEGORY[c.category], c.province, c.approx ? "posición aproximada" : ""].filter(Boolean).map(esc).join(" · ");

export default definePlugin({
  id: "camaras",
  webApi: 1,
  widgets: [{
    id: "cerca",
    title: "Cámaras cerca",
    category: "camaras",
    span: 12,
    order: 40,
    pages: ["panel", "ficha"],
    refreshMs: 120000,
    async render(el, { api, qs, esc, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      const get = async (kind, extra) => {
        try { return (await api(`/x/camaras/cerca${qs({ location_id: location.id, kind, ...extra })}`)).data; } catch { return []; }
      };
      const [cams, live] = await Promise.all([get("image", { limit: 6 }), get("link", { limit: 6, radius_km: 60 })]);
      if (!cams.length && !live.length) { el.innerHTML = `<div class="empty">No hay cámaras activas cerca de ${esc(location.name)}.</div>`; return; }
      const stamp = Math.floor(Date.now() / 120000);
      const grid = cams.length ? `<div class="cam-grid">${cams.map((c) => `<figure class="cam">
          <a href="${img(c, stamp)}" target="_blank" rel="noopener"><img src="${img(c, stamp)}" alt="Cámara ${esc(c.title)}" loading="lazy"></a>
          <figcaption><b>${esc(c.title)}</b> <span class="muted">${c.distance_km} km${c.destination ? ` · hacia ${esc(c.destination)}` : ""}</span><br>
            <span class="muted"><a href="${esc(c.link)}" target="_blank" rel="noopener">${esc(c.credit)}</a></span><br><small class="muted">${stampText(c)}</small></figcaption></figure>`).join("")}</div>
        <div class="attr">Se piden al proveedor cada pocos minutos · pulsa para ampliar</div>` : "";
      const first = live[0];
      const links = live.length ? `<h3 class="sub">Cámaras en vivo en la web de su titular</h3>
        <p><a class="button primary" href="${esc(linkOf(first))}" target="_blank" rel="noopener">${CAM_ICON} Cámara en vivo más cercana</a>
          <span class="muted">${esc(first.title)} · ${kmText(first)}</span></p>
        <ul class="list">${live.map((c) => `<li><b>${esc(c.title)}</b> <span class="muted">${kmText(c)} · ${tag(c, esc)}</span><br>
          <a href="${esc(linkOf(c))}" target="_blank" rel="noopener">Ver en vivo ↗</a>${c.station_url
            ? ` · <a href="${esc(c.station_url)}" target="_blank" rel="noopener">Datos en vivo de la estación ↗</a>` : ""}
          <br><small class="muted">${esc(c.credit)}</small></li>`).join("")}</ul>` : "";
      el.innerHTML = `${grid}${links}
        <style>.cam-grid{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}
          .cam{margin:0}.cam img{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:8px;background:var(--panel-2);display:block}
          .cam figcaption{font-size:12px;margin-top:4px}</style>`;
    },
  }],
  overlays: [{
    id: "camaras",
    label: "Cámaras en vivo (tráfico, puertos, playas, ciudades)",
    defaultOn: false,
    refreshMs: 1800000,   // el catálogo cambia cada día; las imágenes se piden al abrir la ficha
    // Solo los proveedores activos: cambian con los ajustes del addon
    attribution: (items) => [...new Set((items || []).map((c) => c.credit.split(" · ")[0]))].join(" · ") || "Cámaras públicas",
    load: async (ctx) => {
      try { return (await ctx.api("/x/camaras/todas")).data; } catch (e) {
        ctx.toast?.("No se pudieron cargar las cámaras. Se reintenta en unos minutos."); return [];
      }
    },
    // De imagen, en azul; las de solo enlace, por tipo (puerto, playa…) o en gris. Los nombres solo se ven de cerca
    mark: (c) => ({ id: c.id, lon: c.lon, lat: c.lat, alt_m: 0, color: c.kind === "link" ? (COLOR[c.category] || "#64748b") : "#0e7490",
      size: 5, label: c.title, labelMaxDistance: 3e4 }),
    pick: (c, ctx) => ctx.ui.show(`<b>${ctx.esc(c.title)}</b>${c.category ? ` <small>${tag(c, ctx.esc)}</small>` : ""}<br>${c.kind === "link"
      ? `<a class="button primary" href="${ctx.esc(linkOf(c))}" target="_blank" rel="noopener">${CAM_ICON} Ver en vivo</a>${c.station_url
        ? `<br><a href="${ctx.esc(c.station_url)}" target="_blank" rel="noopener">Datos en vivo de la estación ↗</a>` : ""}`
      : `<img src="/v1/x/camaras/${encodeURIComponent(c.id)}/imagen?t=${Date.now()}" alt="Cámara ${ctx.esc(c.title)}" style="width:100%;border-radius:6px;margin-top:6px">`}
      <br><small><a href="${ctx.esc(c.link)}" target="_blank" rel="noopener">${ctx.esc(c.credit)}</a>${c.kind === "link" ? "" : ` · ${stampText(c)}`}</small>`),
    status: (items) => (items.length ? `${items.length} cámaras · ${items.filter((c) => c.kind === "image").length} con imagen`
      : "Sin cámaras activas (revisa los ajustes del addon)"),
  }],
});

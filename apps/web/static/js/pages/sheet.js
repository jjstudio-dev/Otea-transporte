// Página Lugar (antes Ficha): todo sobre la ubicación elegida. El contenido lo ponen los plugins (pages: ["ficha"]),
// como city-info (municipio, foto y servicios cercanos); aquí van los datos de la ubicación y lo que tiene cerca.
import { api, esc, qs } from "../api.js";
import { card as nearCard } from "../nearby.js";
import { renderWidgets } from "../plugins.js";

export async function renderSheet(view, app) {
  const loc = app.location;
  if (!loc) { view.innerHTML = `<div class="empty">Añade una ubicación con el buscador para ver su ficha.</div>`; return; }
  view.innerHTML = `
  <div class="grid">
    <div class="card"><h2>${esc(loc.name)} <span class="right muted">${esc([loc.admin1, loc.country].filter(Boolean).join(", "))}</span></h2>
      <dl class="kv" style="max-width:520px">
        <dt>Coordenadas</dt><dd>${loc.lat.toFixed(4)}, ${loc.lon.toFixed(4)}</dd>
        <dt>Altitud del modelo</dt><dd>${loc.elevation_m != null ? `${Math.round(loc.elevation_m)} m` : "–"}</dd>
        <dt>Zona horaria</dt><dd>${esc(loc.timezone)}</dd>
        <dt>Radio de vigilancia</dt><dd>${loc.watch_radius_km} km</dd>
      </dl>
      <p class="row"><a href="#riesgos">Riesgos alrededor</a> <a href="#ajustes/ubicaciones">Editar ubicación</a>
        <a href="mapa.html#${loc.lat.toFixed(4)},${loc.lon.toFixed(4)},9;v=2d">Ver en el mapa ↗</a></p>
    </div>
    <div class="card" id="shNear"><h2>Lo importante cerca</h2><div class="near-grid"><div class="skeleton"><i></i><i></i></div></div></div>
    <div id="shWidgets" style="display:contents"></div>
  </div>`;
  api(`/nearby${qs({ location_id: loc.id, min_level: "yellow" })}`).then(({ data }) => {
    view.querySelector("#shNear .near-grid").innerHTML = data.items.length ? data.items.map((it) => nearCard(it)).join("")
      : `<div class="muted" style="grid-column:1/-1"><span class="dot green"></span> Sin avisos ni alertas a menos de ${loc.watch_radius_km} km.</div>`;
  }).catch((e) => { view.querySelector("#shNear .near-grid").innerHTML = `<span class="err">${esc(e.message)}</span>`; });
  const n = await renderWidgets(view.querySelector("#shWidgets"), "ficha", { location: loc, app });
  if (!n) view.querySelector("#shWidgets").insertAdjacentHTML("beforeend",
    `<div class="card"><div class="empty">Activa el plugin city-info para ver la ficha del municipio.</div></div>`);
}

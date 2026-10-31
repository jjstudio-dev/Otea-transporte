// Parte web de nieve (webApi 1): estaciones de esquí con nieve de modelo y calidad estimada, y su selección.
import { definePlugin } from "/js/plugins.js";

const cm = (v) => (v == null ? "–" : `${Math.round(v * 100)} cm`);
const deg = (v) => (v == null ? "–" : `${Math.round(v)} °C`);
const QUALITY = { powder: "ok", spring: "ok", packed: "", hard: "warn", wet: "warn", wind: "warn", none: "muted" };

function card(s, { esc, fmtTime }) {
  if (s.pending) return `<div class="snow-card"><h3>${esc(s.name)}</h3><div class="muted">Pidiendo datos…</div></div>`;
  const q = s.quality || {};
  const days = (s.forecast || []).map((d) => `<span title="${esc(fmtTime(d.from, null, { weekday: "long" }))}">${
    d.snowfall_m >= 0.005 ? `<b>${Math.round(d.snowfall_m * 100)}</b>` : "·"}</span>`).join(" ");
  return `<div class="snow-card">
    <h3>${esc(s.name)} <span class="muted" style="font-weight:400">${esc(s.country)}${s.distance_km != null ? ` · ${s.distance_km} km` : ""}</span></h3>
    <div><span class="pill ${QUALITY[q.code] ?? ""}" title="${esc(q.note || "")}">${esc(q.label || "–")}</span></div>
    <dl class="kv">
      <dt>Espesor ${s.base_m} m / ${s.top_m} m</dt><dd>${cm(s.depth_base_m)} / ${cm(s.depth_top_m)}</dd>
      <dt>Nieve nueva 24 h / 72 h</dt><dd>${cm(s.new_24h_m)} / ${cm(s.new_72h_m)}</dd>
      <dt>Temperatura base / cima</dt><dd>${deg(s.temp_base)} / ${deg(s.temp_top)}</dd>
      <dt>Isocero (0 °C)</dt><dd>${s.freezing_level == null ? "–" : `${Math.round(s.freezing_level / 50) * 50} m`}</dd>
      <dt>Viento en cima</dt><dd>${s.wind_top == null ? "–" : `${Math.round(s.wind_top * 3.6)} km/h (rachas ${Math.round((s.gust_top || 0) * 3.6)})`}</dd>
      <dt>Nevadas 7 días (cm)</dt><dd>${days}</dd>
    </dl>
    ${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">Parte oficial de pistas ↗</a>` : `<span class="muted">Sin parte oficial enlazado</span>`}
  </div>`;
}

async function picker(el, ctx, rerender) {
  const { api, esc, toast } = ctx;
  const cat = (await api("/x/nieve/estaciones")).data;
  const zones = Object.entries(cat.zones).map(([z, name]) => {
    const rows = cat.stations.filter((s) => s.zone === z).sort((a, b) => (a.distance_km ?? 1e9) - (b.distance_km ?? 1e9));
    return `<fieldset><legend>${esc(name)}</legend>${rows.map((s) => `<label class="pill"><input type="checkbox" value="${esc(s.id)}"${
      s.selected ? " checked" : ""}>${esc(s.name)}${s.distance_km != null ? ` <span class="muted">${s.distance_km} km</span>` : ""}</label>`).join(" ")}</fieldset>`;
  }).join("");
  el.innerHTML = `<p class="muted">${cat.automatic ? `Ahora: automático (a menos de ${cat.radius_km} km de tus ubicaciones).` : "Ahora: elegidas a mano."} Máximo ${cat.max}.</p>
    ${zones}<div class="row" style="gap:8px;margin-top:8px"><button type="button" data-save>Guardar</button>
    <button type="button" data-auto>Volver a las cercanas</button></div>`;
  const send = async (ids) => {
    try {
      await api("/x/nieve/seleccion", { method: "PUT", body: JSON.stringify({ ids }) });
      toast?.("Estaciones guardadas");
      rerender();
    } catch (e) { toast?.(`No se pudo guardar: ${e.message}`); }
  };
  el.querySelector("[data-save]").onclick = () => send([...el.querySelectorAll("input:checked")].map((i) => i.value));
  el.querySelector("[data-auto]").onclick = () => send(null);
}

export default definePlugin({
  id: "nieve",
  webApi: 1,
  widgets: [{
    id: "nieve",
    title: "Nieve · estaciones de esquí",
    category: "montana",
    span: 12,
    order: 14,
    pages: ["panel"],
    async render(el, ctx) {
      const { api, qs, esc, location } = ctx;
      const d = (await api(`/x/nieve/resumen${qs({ location_id: location?.id })}`)).data;
      const list = d.stations.length
        ? `<div class="snow-grid">${d.stations.map((s) => card(s, ctx)).join("")}</div>`
        : `<div class="empty">No hay estaciones ${d.automatic ? "cerca de tus ubicaciones" : "elegidas"}. Elige alguna abajo.</div>`;
      el.innerHTML = `<style>
          .snow-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
          .snow-card { border: 1px solid var(--line); border-radius: 8px; padding: 10px; display: grid; gap: 6px; }
          .snow-card h3 { margin: 0; font-size: 15px; }
          .snow-pick fieldset { border: 1px solid var(--line); border-radius: 8px; margin: 6px 0; }
          .snow-pick label { margin: 2px; }
        </style>${list}
        <details class="snow-pick"${d.stations.length ? "" : " open"}><summary>Elegir estaciones</summary><div>Cargando…</div></details>
        <div class="attr">Nieve de modelo (Open-Meteo) en la cota base y la cima · calidad estimada, no observada · el estado de las pistas, en el parte oficial</div>`;
      const box = el.querySelector(".snow-pick");
      const load = () => picker(box.querySelector("div"), ctx, () => this.render(el, ctx)).catch((e) => {
        box.querySelector("div").innerHTML = `<span class="err">${esc(e.message)}</span>`; });
      if (box.open) load(); else box.addEventListener("toggle", load, { once: true });
    },
  }],
});

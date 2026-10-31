import { definePlugin } from "/js/plugins.js";

const STATUS = { fresh: "reciente", stale: "antiguo", expired: "caducado" };
const QUALITY = { good: "QC bueno", probably_good: "QC probablemente bueno", unchecked: "sin validar", rejected: "QC rechazado" };
const DATE = { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" };
const value = (r) => r.sea_level_m == null ? "Sin dato válido" : `${r.sea_level_m.toLocaleString("es-ES", { maximumFractionDigits: 3 })} m`;
const label = (r) => `${r.provider} · ${r.platform}${r.sensor ? ` · ${r.sensor}` : ""}`;
const stamp = (r, ctx) => ctx.esc(ctx.fmtTime(r.observed_at, "UTC", DATE)) + " UTC";
const original = (r, ctx) => `<a href="${ctx.esc(r.url)}" target="_blank" rel="noopener noreferrer">Dato original</a>`;

export default definePlugin({
  id: "emodnet-physics",
  webApi: 1,
  widgets: [{
    id: "mareografos", title: "Nivel del mar medido · EMODnet", category: "mar",
    span: 12, order: 45, pages: ["panel"], refreshMs: 300000,
    async render(el, ctx) {
      const result = await ctx.api("/x/emodnet-physics/estaciones");
      const rows = [...result.data.stations].sort((a, b) => b.observed_at.localeCompare(a.observed_at));
      const row = (r) => `<tr><td>${ctx.esc(label(r))}<div class="muted">${r.lat.toFixed(4)}, ${r.lon.toFixed(4)}</div></td>
        <td>${value(r)}</td><td>${stamp(r, ctx)}<div class="muted">${STATUS[r.status]} · ${QUALITY[r.quality]}</div></td>
        <td>${original(r, ctx)}</td></tr>`;
      const table = (items) => `<div style="overflow-x:auto"><table aria-label="Mareógrafos EMODnet"><thead>
        <tr><th>Estación</th><th>Nivel local</th><th>Medición</th><th>Fuente</th></tr></thead>
        <tbody>${items.map(row).join("")}</tbody></table></div>`;
      el.innerHTML = `<p class="muted">Entorno de Península, Baleares y Canarias.</p>
        ${result.meta.warnings.map((w) => `<p class="muted">${ctx.esc(w)}</p>`).join("")}
        ${rows.length ? table(rows.slice(0, 8)) : '<div class="empty">Sin mediciones disponibles en las últimas 48 horas.</div>'}
        ${rows.length > 8 ? `<details><summary>Ver otras ${rows.length - 8} estaciones</summary>${table(rows.slice(8))}</details>` : ""}
        <div class="attr">EMODnet Physics y proveedores originales · CC BY-SA (versión no indicada).
          Consulta: ${ctx.esc(ctx.fmtTime(result.data.fetched_at, "UTC", DATE))} UTC.</div>`;
    },
  }],
  overlays: [{
    id: "mareografos", label: "Nivel del mar medido (EMODnet)", defaultOn: false,
    refreshMs: 300000, attribution: "EMODnet Physics · CC BY-SA",
    load: async (ctx) => (await ctx.api("/x/emodnet-physics/estaciones")).data.stations,
    mark: (r) => ({ id: r.id, lat: r.lat, lon: r.lon, alt_m: 0, size: 7,
      color: r.status === "fresh" && r.sea_level_m != null ? "#0a84ff" : "#8e8e93",
      label: label(r), labelMaxDistance: 1.5e5 }),
    pick: (r, ctx) => ctx.ui.show(`<b>${ctx.esc(label(r))}</b><br>${value(r)} · nivel respecto al datum local<br>
      ${stamp(r, ctx)} · ${STATUS[r.status]}<br>${QUALITY[r.quality]}<br>${original(r, ctx)}<br>No apto para navegación.`),
    status: (rows) => `${rows.length} estaciones · ${rows.filter((r) => r.status === "fresh" && r.sea_level_m != null).length} con dato reciente`,
  }],
});

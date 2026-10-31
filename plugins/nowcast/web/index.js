// Parte web de nowcast (webApi 1): la lluvia de las próximas 3 horas, cada 15 minutos.
import { definePlugin } from "/js/plugins.js";

export default definePlugin({
  id: "nowcast",
  webApi: 1,
  widgets: [{
    id: "proximas",
    title: "Lluvia en las próximas horas",
    category: "tiempo",
    span: 4,
    order: 7,
    refreshMs: 900000,
    async render(el, { api, esc, fmtTime, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Añade una ubicación.</div>`; return; }
      const d = (await api(`/x/nowcast/${encodeURIComponent(location.id)}`)).data;
      if (d.status !== "ok") { el.innerHTML = `<div class="empty">Aún sin previsión de los próximos minutos.</div>`; return; }
      const head = d.raining ? "Lloviendo ya" : d.starts_in_min == null ? "Sin lluvia en las próximas 3 horas"
        : `Lluvia en ~${d.starts_in_min} min`;
      const max = Math.max(1, ...d.points.map((p) => p[1] || 0));
      el.innerHTML = `<div class="big" style="font-size:24px">${esc(head)}</div>
        <div class="muted">${d.mm_1h} mm en la próxima hora · ${d.mm_3h} mm en 3 horas</div>
        <div class="nc-bars" role="img" aria-label="Lluvia cada 15 minutos">${d.points.map(([t, v]) =>
          `<span title="${esc(fmtTime(t, location.timezone, { hour: "2-digit", minute: "2-digit" }))}: ${v ?? 0} mm"
            style="height:${Math.max(2, ((v || 0) / max) * 48)}px"></span>`).join("")}</div>
        <div class="row muted" style="justify-content:space-between;font-size:11px"><span>ahora</span><span>+3 h</span></div>
        <style>.nc-bars{display:flex;align-items:flex-end;gap:3px;height:52px;margin-top:10px}
          .nc-bars span{flex:1;background:var(--cat-agua);border-radius:2px;opacity:.85}</style>`;
    },
  }],
});

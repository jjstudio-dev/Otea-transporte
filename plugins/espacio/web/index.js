// Parte web de espacio (webApi 1): próximos lanzamientos y probabilidad de aurora en tus ubicaciones.
import { definePlugin } from "/js/plugins.js";

export default definePlugin({
  id: "espacio",
  webApi: 1,
  widgets: [{
    id: "cielo",
    title: "Espacio · lanzamientos y auroras",
    category: "cielo",
    span: 6,
    order: 36,
    pages: ["tema-cielo"],
    async render(el, { api, esc, fmtTime }) {
      const d = (await api("/x/espacio/resumen")).data;
      const au = d.aurora.locations;
      el.innerHTML = `<h3 class="sub">Auroras ahora</h3>${au.length ? `<ul class="list">${au.map((a) => `<li>${esc(a.name)}:
          <b>${a.chance_pct} %</b> <span class="muted">${a.night ? "de noche" : "de día"}${a.chance_pct >= 10 && a.night ? " · ¡mira al norte!" : ""}</span></li>`).join("")}</ul>`
        : `<div class="muted">Sin ubicaciones.</div>`}
        <h3 class="sub">Próximos lanzamientos</h3>${d.launches.length ? `<ul class="list">${d.launches.slice(0, 6).map((l) => `<li>
          <b>${esc(l.name)}</b>${l.near ? ` <span class="pill lvl-yellow">a ${l.near.distance_km} km de ${esc(l.near.name)}</span>` : ""}
          <div class="muted">${esc(fmtTime(l.net, undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }))}
            · ${esc(l.place || l.pad || "")} · ${esc(l.status || "")}</div></li>`).join("")}</ul>` : `<div class="muted">Sin datos de lanzamientos todavía.</div>`}
        <div class="attr">Launch Library 2 (The Space Devs) · NOAA SWPC OVATION</div>`;
    },
  }],
});

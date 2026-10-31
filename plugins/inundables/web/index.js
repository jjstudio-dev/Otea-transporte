// Parte web de inundables (webApi 1): ¿está la ubicación en zona inundable? (SNCZI del MITECO)
import { definePlugin } from "/js/plugins.js";

const PERIODS = [["T10", "Frecuente", "10 años"], ["T100", "Media", "100 años"], ["T500", "Rara", "500 años"]];

export default definePlugin({
  id: "inundables",
  webApi: 1,
  widgets: [{
    id: "zonas",
    title: "Zonas inundables",
    category: "agua",
    span: 6,
    order: 8,
    pages: ["ficha"],
    async render(el, { api, esc, location }) {
      if (!location) { el.innerHTML = `<div class="empty">Elige una ubicación.</div>`; return; }
      const d = (await api(`/x/inundables/${encodeURIComponent(location.id)}`)).data;
      if (d.status !== "ok") { el.innerHTML = `<div class="empty">Consultando la cartografía de zonas inundables…</div>`; return; }
      const inside = PERIODS.find(([k]) => d.in_zone[k]);
      const map = `mapa.html#${location.lat.toFixed(4)},${location.lon.toFixed(4)},14;v=2d;l=inundables.t10,inundables.t100,inundables.t500`;
      el.innerHTML = `<div class="row" style="gap:10px;align-items:flex-start">
          <span class="dot ${inside ? (inside[0] === "T10" ? "red" : inside[0] === "T100" ? "orange" : "yellow") : d.near_t100_500m ? "yellow" : "green"}"
            style="margin-top:6px"></span><div><b>${esc(d.summary)}</b>
          ${d.zone ? `<div class="muted">Zona ${esc(d.zone)}</div>` : ""}</div></div>
        <table style="margin-top:8px"><thead><tr><th>Probabilidad</th><th>Periodo de retorno</th><th>¿Dentro?</th></tr></thead><tbody>
        ${PERIODS.map(([k, name, years]) => `<tr><td>${name}</td><td>${years}</td><td>${d.in_zone[k] ? `<b class="err">sí</b>` : "no"}</td></tr>`).join("")}
        </tbody></table>
        <p class="row"><a href="${esc(map)}">Ver las zonas en el mapa</a>${d.info_url ? ` <a href="${esc(d.info_url)}" target="_blank" rel="noopener">Ficha oficial</a>` : ""}</p>
        <div class="attr">SNCZI · MITECO. Las láminas son estudios oficiales de qué zonas se inundan con crecidas de cada periodo de
          retorno, no una previsión. Con un aviso de crecida o lluvia cerca, «Lo importante cerca» lo destaca más.</div>`;
    },
  }],
});

// Parte web de embalses (webApi 1): reserva de agua de España y de cada cuenca (boletín semanal del MITECO).
import { definePlugin } from "/js/plugins.js";

const KEY = "dt.embalses.ambito";            // cuenca elegida en este dispositivo
const n1 = (v) => (v == null ? "–" : v.toLocaleString("es-ES", { maximumFractionDigits: 1 }));
const sign = (v) => (v == null ? "–" : `${v > 0 ? "+" : ""}${n1(v)}`);
const bar = (pct) => `<span class="emb-bar" aria-hidden="true"><i style="width:${Math.max(0, Math.min(100, pct ?? 0))}%"></i></span>`;
const level = (pct, mean) => (pct == null ? "" : mean != null && pct < mean - 15 ? "warn" : pct < 25 ? "err" : "");

function get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }
function set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* sin almacenamiento */ } }

export default definePlugin({
  id: "embalses",
  webApi: 1,
  widgets: [{
    id: "reserva",
    title: "Embalses · reserva de agua",
    category: "agua",
    span: 12,
    order: 18,
    pages: ["panel"],
    async render(el, ctx) {
      const { api, esc, fmtTime, chart, timeAxis, valueAxis } = ctx;
      const d = (await api("/x/embalses/resumen")).data;
      if (d.status !== "ok") { el.innerHTML = `<div class="empty">Aún no se ha leído el boletín (sale cada martes).</div>`; return; }
      const chosen = get(KEY, "espana");
      const blocks = [d.national, ...d.ambitos].filter(Boolean);
      const cur = blocks.find((b) => b.slug === chosen) || d.national;
      const res = d.reservoirs.filter((r) => cur.slug === "espana" || r.ambito_slug === cur.slug);
      el.innerHTML = `<div class="row" style="gap:24px;align-items:flex-end;flex-wrap:wrap">
          <div><div class="big">${n1(cur.pct)} %</div><div class="muted">${esc(cur.name)} · ${n1(cur.volume_hm3)} de ${n1(cur.capacity_hm3)} hm³</div></div>
          <dl class="kv" style="min-width:240px">
            <dt>Esta semana</dt><dd>${sign(cur.week_change_pct)} puntos</dd>
            <dt>Hace un año</dt><dd>${n1(cur.last_year_pct)} %</dd>
            <dt>Media de ${cur.years_in_mean} años</dt><dd>${n1(cur.mean10_pct)} %</dd></dl>
          <label style="margin-left:auto">Cuenca <select data-ambito>${blocks.map((b) =>
            `<option value="${esc(b.slug)}" ${b.slug === cur.slug ? "selected" : ""}>${esc(b.name)} · ${n1(b.pct)} %</option>`).join("")}</select></label></div>
        <div class="emb-grid">${d.ambitos.map((a) => `<button type="button" class="emb-row ${a.slug === cur.slug ? "on" : ""}" data-slug="${esc(a.slug)}">
          <span>${esc(a.name)}</span>${bar(a.pct)}<b class="${level(a.pct, a.mean10_pct)}">${n1(a.pct)} %</b></button>`).join("")}</div>
        <div class="chart short emb-chart"></div>
        <details><summary>${res.length} embalses${cur.slug === "espana" ? " de España" : ` de ${esc(cur.name)}`}</summary>
          <div style="overflow-x:auto"><table><thead><tr><th>Embalse</th><th>Lleno</th><th></th><th>hm³</th><th>Semana</th><th>Hace un año</th></tr></thead>
          <tbody>${res.map((r) => `<tr><td>${esc(r.name)}${r.hydro ? ` <span class="pill" title="Hidroeléctrico">hidro</span>` : ""}
            ${cur.slug === "espana" ? `<div class="muted">${esc(r.ambito)}</div>` : ""}</td><td><b>${n1(r.pct)} %</b></td><td>${bar(r.pct)}</td>
            <td>${n1(r.volume_hm3)} / ${n1(r.capacity_hm3)}</td><td>${sign(r.week_change_hm3)}</td><td>${n1(r.last_year_pct)} %</td></tr>`).join("")}</tbody></table></div></details>
        <div class="attr">Boletín hidrológico del MITECO · datos del ${esc(fmtTime(d.date, "UTC", { day: "numeric", month: "long", year: "numeric" }))} · se publica cada martes</div>
        <style>
          .emb-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 4px 16px; margin: 12px 0; }
          .emb-row { display: grid; grid-template-columns: 1fr 90px 56px; gap: 8px; align-items: center; text-align: left;
            border: 0; background: transparent; padding: 4px 6px; border-radius: 6px; }
          .emb-row.on, .emb-row:hover { background: var(--panel-2); }
          .emb-row b { text-align: right; font-variant-numeric: tabular-nums; }
          .emb-bar { display: inline-block; width: 90px; height: 8px; border-radius: 4px; background: var(--panel-2); overflow: hidden; vertical-align: middle; }
          .emb-bar i { display: block; height: 100%; background: var(--cat-agua); }
        </style>`;
      const pick = (slug) => { set(KEY, slug); this.render(el, ctx); };
      el.querySelector("[data-ambito]").addEventListener("change", (e) => pick(e.target.value));
      el.querySelectorAll("[data-slug]").forEach((b) => b.addEventListener("click", () => pick(b.dataset.slug)));
      const hist = await api(`/x/embalses/serie/${encodeURIComponent(cur.slug)}?years=6`).then((r) => r.data.points).catch(() => []);
      if (hist.length) {
        chart(el.querySelector(".emb-chart"), {
          xAxis: timeAxis(), yAxis: valueAxis("% lleno", { min: 0, max: 100, scale: false }),
          series: [{ name: cur.name, type: "line", showSymbol: false, areaStyle: { opacity: 0.15 }, data: hist }],
        });
      } else el.querySelector(".emb-chart").remove();
    },
  }],
});

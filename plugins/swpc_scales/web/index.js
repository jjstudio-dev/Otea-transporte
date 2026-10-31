// Parte web de swpc-scales (webApi 1): escalas NOAA G/S/R ahora y previsión de 3 días.
import { definePlugin } from "/js/plugins.js";

const NAME = { g: "Tormenta geomagnética", s: "Radiación solar", r: "Apagón de radio" };
const WORD = ["sin", "menor", "moderada", "fuerte", "severa", "extrema"];
const cls = (v) => (v >= 3 ? "err" : v >= 1 ? "warn" : "ok");
const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)} %`);

export default definePlugin({
  id: "swpc-scales",
  webApi: 1,
  widgets: [{
    id: "scales",
    title: "Clima espacial · escalas NOAA",
    category: "cielo",
    span: 6,
    order: 31,
    pages: ["panel", "riesgos"],
    async render(el, { api, qs, esc }) {
      const since = qs({ from: new Date(Date.now() - 2 * 86400e3).toISOString() });
      const get = async (key) => { try { return (await api(`/series/${key}${since}`)).data; } catch { return []; } };
      const keys = ["swpc.scale_g", "swpc.scale_s", "swpc.scale_r", "swpc.prob_s1", "swpc.prob_r1", "swpc.prob_r3"];
      const [g, s, r, ps, pr1, pr3] = await Promise.all(keys.map(get));
      const now = (rows) => rows.filter((p) => p.kind === "observed").at(-1);
      const cur = { g: now(g), s: now(s), r: now(r) };
      if (!cur.g && !cur.s && !cur.r) { el.innerHTML = `<div class="empty">Sin datos de las escalas todavía.</div>`; return; }
      const fc = (rows) => Object.fromEntries(rows.filter((p) => p.kind === "forecast").map((p) => [p.t.slice(0, 10), p.v]));
      const [fg, fs, f1, f3] = [fc(g), fc(ps), fc(pr1), fc(pr3)];
      const days = [...new Set([...Object.keys(fg), ...Object.keys(fs), ...Object.keys(f1)])].sort().slice(-3);
      const badge = (k) => {
        const v = cur[k]?.v;
        return `<div><span class="big ${v == null ? "" : cls(v)}">${k.toUpperCase()}${v == null ? "–" : v}</span>
          <div class="muted">${esc(NAME[k])}${v == null ? "" : ` · ${esc(WORD[v] || "")}`}</div></div>`;
      };
      el.innerHTML = `<div class="row" style="gap:24px">${["g", "s", "r"].map(badge).join("")}</div>
        ${days.length ? `<table aria-label="Previsión de las escalas NOAA"><thead><tr><th>Día</th><th>G prevista</th>
          <th>S1+</th><th>R1–R2</th><th>R3+</th></tr></thead><tbody>${days.map((d) => `<tr><td>${esc(d.slice(5))}</td>
          <td class="${fg[d] == null ? "" : cls(fg[d])}">${fg[d] == null ? "–" : "G" + fg[d]}</td><td>${pct(fs[d])}</td>
          <td>${pct(f1[d])}</td><td>${pct(f3[d])}</td></tr>`).join("")}</tbody></table>` : ""}
        <div class="attr">NOAA SWPC · escalas de 0 a 5. G: auroras y fallos de GNSS · R: radio HF · S: satélites y aviación polar</div>`;
    },
  }],
});

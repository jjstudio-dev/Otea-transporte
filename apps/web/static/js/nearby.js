// Bloques del Panel: «Lo importante cerca» (/v1/nearby) arriba y «España y mundo» al final.
import { api, esc, fmtTime, qs, typeLabel } from "./api.js";
import { prefs } from "./prefs.js";
import { icon } from "./ui.js";

const LEVEL_LABEL = { yellow: "amarillo", orange: "naranja", red: "rojo", green: "normal" };
const SOURCE_LABEL = { saih: "SAIH", meteoalarm: "AEMET/Meteoalarm", mar: "mar", nieve: "nieve", nhc: "NHC",
  "air-watch": "aviación", "emsc-eq": "EMSC", "usgs-eq": "USGS", firms: "FIRMS", gdacs: "GDACS" };
// Icono por tipo: la familia «trafico» junta carreteras y aviación, y su icono es un avión
const KIND_ICON = { road: "carretera" };

export function ago(iso) {
  if (!iso) return "";
  const min = Math.round((Date.now() - Date.parse(iso)) / 60000);
  if (min < -60) return `en ${Math.round(-min / 60)} h`;
  if (min < 0) return `en ${-min} min`;
  if (min < 60) return `hace ${min} min`;
  if (min < 48 * 60) return `hace ${Math.round(min / 60)} h`;
  return `hace ${Math.round(min / 1440)} días`;
}

export function card(it, locName) {
  const where = [locName, it.distance_km != null ? `${Math.round(it.distance_km)} km` : null].filter(Boolean).join(" · ");
  const href = it.url ? `href="${esc(it.url)}" target="_blank" rel="noopener"` : `href="#riesgos"`;
  return `<a class="near-card lvl-${it.level}" data-cat="${esc(it.family)}" ${href}>
    <span class="badge-ico">${icon(KIND_ICON[it.kind] || it.family)}</span>
    <span class="near-body"><b>${esc(it.title)}</b>${it.extra?.forecast ? ` <span class="pill">previsión</span>` : ""}
      ${it.detail ? `<span class="muted">${esc(it.detail)}</span>` : ""}
      <small><span class="dot ${it.level}"></span> ${LEVEL_LABEL[it.level]}${where ? ` · ${esc(where)}` : ""}
        ${it.observed_at ? ` · ${esc(ago(it.observed_at))}` : ""} · ${esc(SOURCE_LABEL[it.source] || it.source || "")}</small></span></a>`;
}

const DIGEST_HIDDEN = "dt.digest.hidden";     // día (AAAA-MM-DD) en que se cerró el parte en este dispositivo

/** «Parte de hoy» (/v1/digest): desde la hora elegida (08:00 por defecto) hasta medianoche; se puede cerrar. */
export async function renderDigest(el, app) {
  const p = prefs().panel;
  const now = new Date();
  const today = now.toLocaleDateString("sv-SE");
  const hhmm = now.toTimeString().slice(0, 5);
  let hidden = null;
  try { hidden = JSON.parse(localStorage.getItem(DIGEST_HIDDEN)); } catch { /* sin almacenamiento */ }
  if (!p.digest_enabled || hhmm < p.digest_time || hidden === today) { el.remove(); return; }
  const d = (await api("/digest")).data;
  const mine = [...d.locations].sort((a, b) => (a.location_id === app.location?.id ? -1 : b.location_id === app.location?.id ? 1 : 0));
  el.innerHTML = `<div class="near-head">${icon("tiempo")}<h2>Parte de hoy</h2>
      <span class="muted">desde las ${esc(p.digest_time)}</span>
      <button type="button" class="icon-btn sm" data-close aria-label="Cerrar el parte hasta mañana" style="margin-left:auto">${icon("cerrar")}</button></div>
    <div class="digest">${mine.map((l, i) => `<div class="digest-loc${i ? " other" : ""}">${l.lines.map((t) => `<p>${esc(t)}</p>`).join("")}</div>`).join("")}
      ${d.world ? `<p class="muted">${esc(d.world)}</p>` : ""}</div>`;
  el.querySelector("[data-close]").addEventListener("click", () => {
    try { localStorage.setItem(DIGEST_HIDDEN, JSON.stringify(today)); } catch { /* sin almacenamiento */ }
    el.remove();
  });
}

/** «Lo importante cerca» de todas las ubicaciones vigiladas, ordenado por gravedad y cercanía. */
export async function renderNearby(el, app) {
  const p = prefs().panel;
  if (!p.nearby_enabled) { el.remove(); return; }
  const d = (await api(`/nearby${qs({ min_level: p.nearby_min_level, limit: p.nearby_max })}`)).data;
  const names = Object.fromEntries(app.locations.map((l) => [l.id, l.name]));
  const n = app.locations.length;
  if (!d.items.length) {
    el.innerHTML = `<div class="near-calm"><span class="dot green"></span> <b>Todo tranquilo</b>
      <span class="muted">cerca de ${n === 1 ? esc(app.locations[0].name) : `tus ${n} ubicaciones`}: sin avisos ni alertas
      ${p.nearby_min_level === "yellow" ? "" : `de nivel ${LEVEL_LABEL[p.nearby_min_level]} o más`}.</span>
      <a class="muted" href="#ajustes/paginas" style="margin-left:auto">Ajustar</a></div>`;
    return;
  }
  el.innerHTML = `<div class="near-head">${icon("riesgos")}<h2>Lo importante cerca</h2>
      <span class="muted">${d.items.length} ${d.items.length === 1 ? "aviso" : "avisos"} · ${n === 1 ? esc(app.locations[0].name) : `${n} ubicaciones`}</span>
      <a class="muted" href="#riesgos" style="margin-left:auto">Ver riesgos</a></div>
    <div class="near-grid">${d.items.map((it) => card(it, n > 1 ? names[it.location_id] : null)).join("")}</div>`;
}

/** «España y mundo», plegable: avisos oficiales de España, grandes eventos del mundo y clima espacial. */
export async function renderWorld(el) {
  if (!prefs().panel.world_enabled) { el.remove(); return; }
  el.innerHTML = `<details class="card world"><summary>${icon("mapa")}<h2>España y mundo</h2>
      <span class="muted">avisos oficiales, grandes terremotos y catástrofes, clima espacial</span></summary>
      <div class="grid world-grid"><div id="wAlerts"></div><div id="wEvents"></div><div id="wSpace"></div></div></details>`;
  const details = el.querySelector("details");
  details.addEventListener("toggle", () => details.open && load(), { once: true });

  async function load() {
    const from = new Date(Date.now() - 7 * 86400e3).toISOString();
    const set = (id, html) => { el.querySelector(id).innerHTML = html; };
    api(`/alerts${qs({ min_severity: "moderate" })}`).then((r) => {
      const by = r.data.summary.by_level || {};
      set("#wAlerts", `<h3 class="sub">Avisos oficiales vigentes</h3>${["red", "orange", "yellow"].map((lv) =>
        `<div class="row"><span class="dot ${lv}"></span> ${by[lv] || 0} de nivel ${LEVEL_LABEL[lv]}</div>`).join("")}
        <a href="#riesgos/mundo">Ver España y mundo</a>`);
    }).catch((e) => set("#wAlerts", `<span class="err">${esc(e.message)}</span>`));
    api(`/events${qs({ from, limit: 1500 })}`).then((r) => {
      const all = r.features.map((f) => f.properties).filter((p) =>   // /events es GeoJSON, sin sobre
        (p.type === "earthquake" && p.magnitude >= 6) || ["orange", "red"].includes(p.properties?.alert))
        .sort((a, b) => (b.magnitude ?? -1) - (a.magnitude ?? -1));
      // El mismo suceso llega de varias fuentes (USGS, EMSC, GDACS): uno por tipo en ±30 min, el que trae magnitud
      const big = all.filter((p, i) => !all.slice(0, i).some((q) => q.type === p.type
        && Math.abs(Date.parse(q.started_at) - Date.parse(p.started_at)) < 30 * 60e3)).slice(0, 6);
      set("#wEvents", `<h3 class="sub">Grandes eventos (7 días)</h3>${big.length ? `<ul class="list">${big.map((p) =>
        `<li><span class="pill">${esc(typeLabel(p.type))}</span> ${esc(p.title || "")}
          <small class="muted">${esc(fmtTime(p.started_at, undefined, { day: "numeric", month: "short" }))}</small></li>`).join("")}</ul>`
        : `<div class="muted">Ningún terremoto de magnitud 6 ni alerta naranja o roja de GDACS.</div>`}`);
    }).catch((e) => set("#wEvents", `<span class="err">${esc(e.message)}</span>`));
    api(`/series/swpc.kp${qs({ from: new Date(Date.now() - 86400e3).toISOString() })}`).then((r) => {
      const kp = r.data.filter((p) => p.kind === "observed").at(-1)?.v;
      const g = kp == null ? null : kp >= 9 ? 5 : kp >= 8 ? 4 : kp >= 7 ? 3 : kp >= 6 ? 2 : kp >= 5 ? 1 : 0;
      set("#wSpace", `<h3 class="sub">Clima espacial</h3>${kp == null ? `<div class="muted">Sin datos de Kp.</div>`
        : `<div class="big" style="font-size:28px">Kp ${kp.toFixed(1)}</div><div class="muted">${g ? `Tormenta geomagnética G${g}` : "Sin tormenta geomagnética"}</div>`}`);
    }).catch(() => set("#wSpace", `<h3 class="sub">Clima espacial</h3><div class="muted">Activa el addon swpc.</div>`));
  }
}

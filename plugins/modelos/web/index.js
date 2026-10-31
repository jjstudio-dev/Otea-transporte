// Predicción en malla en el mapa (addon modelos, fase 2 P2): temperatura, lluvia, nubes, presión y viento.
// La malla llega como números (no como teselas): se pinta con interpolación bilineal y una paleta continua, y las
// isolíneas (isobaras e isotermas) se calculan aquí con marching squares. Así queda nítida a cualquier zoom sin
// fingir más detalle: cada celda del modelo mide ~7 km (ICON-EU) o ~25 km (ECMWF), y la leyenda lo dice.
// Viento animado (fase 2 P3): las componentes u/v del mismo paso van al shell (`flow`), que las anima con partículas.
import { definePlugin } from "/js/plugins.js";

// Escalas fijas por variable (no el mín./máx. de cada paso): el mismo color significa lo mismo en toda la animación
const VARS = {
  temperature_2m: { label: "Temperatura", iso: 4, isoColor: "#ffffffb0",
    stops: [[-10, [44, 26, 107, 230]], [0, [47, 111, 214, 220]], [8, [63, 183, 201, 210]], [14, [124, 207, 107, 210]],
      [20, [242, 214, 75, 215]], [26, [245, 154, 58, 220]], [32, [227, 66, 43, 225]], [40, [156, 31, 110, 230]]] },
  precipitation: { label: "Lluvia", min: 0.1,
    stops: [[0.1, [166, 216, 255, 150]], [1, [59, 143, 240, 200]], [4, [45, 194, 107, 215]], [10, [242, 214, 75, 225]],
      [20, [240, 112, 46, 230]], [40, [214, 38, 107, 235]]] },
  cloud_cover: { label: "Nubosidad", stops: [[5, [205, 210, 220, 0]], [50, [215, 220, 230, 120]], [100, [240, 242, 248, 215]]] },
  pressure_msl: { label: "Presión", iso: 4, isoColor: "#ffffffd0",
    stops: [[984, [91, 63, 168, 120]], [1000, [79, 138, 214, 100]], [1013, [232, 238, 245, 40]], [1025, [242, 180, 90, 100]],
      [1040, [196, 71, 43, 130]]] },
  wind_speed_10m: { label: "Viento", stops: [[0, [47, 79, 168, 60]], [3, [63, 183, 201, 140]], [6, [124, 207, 107, 180]],
    [10, [242, 214, 75, 210]], [15, [240, 112, 46, 225]], [20, [214, 38, 107, 230]], [30, [123, 31, 162, 235]]] },
  vmax_10m: { label: "Racha máxima", stops: [[0, [47, 79, 168, 40]], [8, [63, 183, 201, 140]], [14, [124, 207, 107, 180]],
    [20, [242, 214, 75, 210]], [28, [240, 112, 46, 225]], [36, [214, 38, 107, 230]], [45, [123, 31, 162, 235]]] },
  cape_ml: { label: "CAPE (tormentas)", min: 50,
    stops: [[50, [166, 216, 255, 0]], [250, [124, 207, 107, 150]], [1000, [242, 214, 75, 200]], [2000, [240, 112, 46, 225]],
      [3000, [214, 38, 107, 235]], [4500, [123, 31, 162, 240]]] },
  hzerocl: { label: "Isoterma de 0 °C", iso: 500, isoColor: "#ffffffc0",
    stops: [[0, [44, 26, 107, 200]], [1000, [47, 111, 214, 190]], [2000, [63, 183, 201, 180]], [3000, [124, 207, 107, 190]],
      [4000, [242, 214, 75, 205]], [5000, [240, 112, 46, 220]]] },
  snowlmt: { label: "Cota de nieve", iso: 500, isoColor: "#ffffffc0",
    stops: [[0, [150, 120, 220, 200]], [500, [63, 183, 201, 190]], [1500, [124, 207, 107, 180]], [2500, [242, 214, 75, 200]],
      [3500, [240, 112, 46, 215]]] },
};
// Cambio respecto a la pasada anterior: escala divergente y simétrica; azul baja, rojo sube, 0 transparente
const DIFF_RANGE = { temperature_2m: 5, precipitation: 5, cloud_cover: 50, pressure_msl: 6, wind_speed_10m: 8, vmax_10m: 10, cape_ml: 1500, hzerocl: 800, snowlmt: 800 };
const diffSpec = (variable) => {
  const r = DIFF_RANGE[variable] || 1;
  return (diffSpec[variable] ||= { label: `Cambio de ${VARS[variable].label.toLowerCase()}`,
    stops: [[-r, [33, 102, 172, 235]], [-r / 4, [103, 169, 207, 190]], [-r / 50, [247, 247, 247, 0]], [r / 50, [247, 247, 247, 0]],
      [r / 4, [239, 138, 98, 190]], [r, [178, 24, 43, 235]]] });
};
const MODEL_LABEL = { "icon-eu": "ICON-EU", "ecmwf-ifs": "ECMWF IFS", "ecmwf-aifs": "ECMWF AIFS (IA)" };
const PREFS = "otea.modelos";
const state = { model: "icon-eu", variable: "temperature_2m", step: null, diff: false, flow: true };
try { Object.assign(state, JSON.parse(localStorage.getItem(PREFS) || "{}"), { step: null }); } catch { /* sin almacenamiento */ }
const save = () => {
  try { localStorage.setItem(PREFS, JSON.stringify({ model: state.model, variable: state.variable, diff: state.diff, flow: state.flow })); }
  catch { /* idem */ }
};
const WIND_UV = ["wind_u_10m", "wind_v_10m"];

let catalog = null, catalogAt = 0;
const grids = new Map();            // "modelo/variable/paso@pasada" -> malla decodificada (las últimas, para animar)

/** Paleta → tabla de 256 colores entre el primer y el último umbral. */
function lut(v) {
  if (v._lut) return v._lut;
  const lo = v.stops[0][0], hi = v.stops.at(-1)[0], t = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const x = lo + (hi - lo) * i / 255;
    let j = 1;
    while (j < v.stops.length - 1 && x > v.stops[j][0]) j++;
    const [x0, c0] = v.stops[j - 1], [x1, c1] = v.stops[j], f = Math.min(1, Math.max(0, (x - x0) / (x1 - x0)));
    for (let k = 0; k < 4; k++) t[i * 4 + k] = c0[k] + (c1[k] - c0[k]) * f;
  }
  return (v._lut = { t, lo, hi });
}
const cssColor = (c) => `rgba(${c[0]},${c[1]},${c[2]},${(c[3] / 255).toFixed(2)})`;

/** JSON de la API → malla: valores (Float32Array, NaN = desconocido), de norte a sur y de oeste a este. */
function decodeGrid(d) {
  const bin = atob(d.data), q = new Uint16Array(bin.length / 2);
  for (let i = 0; i < q.length; i++) q[i] = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
  const values = new Float32Array(q.length);
  for (let i = 0; i < q.length; i++) values[i] = q[i] === 65535 ? NaN : d.offset + q[i] * d.scale;
  const [west, south, east, north] = d.bbox;
  return { ...d, west, south, east, north, values, data: undefined };
}
/** Valor bilineal; dentro de la media celda del borde se toma el de la celda (sin inventar fuera de la malla). */
function valueAt(g, lon, lat) {
  const fx = (lon - g.west) / g.dx, fy = (g.north - lat) / g.dy;
  if (fx < -0.5 || fy < -0.5 || fx > g.nx - 0.5 || fy > g.ny - 0.5) return null;
  const x = Math.min(Math.max(fx, 0), g.nx - 1), y = Math.min(Math.max(fy, 0), g.ny - 1);
  const x0 = Math.min(Math.floor(x), g.nx - 2), y0 = Math.min(Math.floor(y), g.ny - 2), tx = x - x0, ty = y - y0;
  const v = g.values, i = y0 * g.nx + x0;
  const a = v[i], b = v[i + 1], c = v[i + g.nx], d = v[i + g.nx + 1];
  if (Number.isNaN(a + b + c + d)) return null;
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}

/** Isolíneas por marching squares, unidas en líneas largas: [{level, coords: [[lon, lat], …]}]. */
function isolines(g, every) {
  const out = [], v = g.values, nx = g.nx, ny = g.ny;
  let lo = Infinity, hi = -Infinity;
  for (const x of v) if (!Number.isNaN(x)) { lo = Math.min(lo, x); hi = Math.max(hi, x); }
  for (let level = Math.ceil(lo / every) * every; level <= hi; level += every) {
    const segs = [];
    // Punto de corte en una arista: h = horizontal (x,y)-(x+1,y); v = vertical (x,y)-(x,y+1)
    const cut = (kind, x, y) => {
      const a = v[y * nx + x], b = kind === "h" ? v[y * nx + x + 1] : v[(y + 1) * nx + x], t = (level - a) / (b - a);
      return { key: `${kind}${x},${y}`, gx: kind === "h" ? x + t : x, gy: kind === "h" ? y : y + t };
    };
    for (let y = 0; y < ny - 1; y++) {
      for (let x = 0; x < nx - 1; x++) {
        const tl = v[y * nx + x], tr = v[y * nx + x + 1], bl = v[(y + 1) * nx + x], br = v[(y + 1) * nx + x + 1];
        if (Number.isNaN(tl + tr + bl + br)) continue;
        const idx = (tl >= level) << 3 | (tr >= level) << 2 | (br >= level) << 1 | (bl >= level);
        if (idx === 0 || idx === 15) continue;
        const T = () => cut("h", x, y), R = () => cut("v", x + 1, y), B = () => cut("h", x, y + 1), L = () => cut("v", x, y);
        const centre = (tl + tr + bl + br) / 4 >= level;
        switch (idx) {
          case 1: case 14: segs.push([L(), B()]); break;
          case 2: case 13: segs.push([B(), R()]); break;
          case 3: case 12: segs.push([L(), R()]); break;
          case 4: case 11: segs.push([T(), R()]); break;
          case 6: case 9: segs.push([T(), B()]); break;
          case 7: case 8: segs.push([L(), T()]); break;
          case 5: if (centre) segs.push([L(), T()], [B(), R()]); else segs.push([L(), B()], [T(), R()]); break;
          case 10: if (centre) segs.push([T(), R()], [L(), B()]); else segs.push([L(), T()], [B(), R()]); break;
        }
      }
    }
    // Unir segmentos por sus puntos compartidos
    const ends = new Map(), used = new Uint8Array(segs.length);
    segs.forEach(([p, q], i) => { for (const e of [p, q]) (ends.get(e.key) || ends.set(e.key, []).get(e.key)).push(i); });
    const other = (i, key) => (segs[i][0].key === key ? segs[i][1] : segs[i][0]);
    for (let i = 0; i < segs.length; i++) {
      if (used[i]) continue;
      used[i] = 1;
      const line = [segs[i][0], segs[i][1]];
      for (const forward of [true, false]) {
        for (;;) {
          const tip = forward ? line.at(-1) : line[0];
          const next = (ends.get(tip.key) || []).find((j) => !used[j]);
          if (next == null) break;
          used[next] = 1;
          const p = other(next, tip.key);
          if (forward) line.push(p); else line.unshift(p);
        }
      }
      if (line.length >= 3) out.push({ level, coords: line.map((p) => [g.west + p.gx * g.dx, g.north - p.gy * g.dy]) });
    }
  }
  return out;
}

async function loadCatalog(ctx) {
  if (catalog && Date.now() - catalogAt < 10 * 60e3) return catalog;
  catalog = (await ctx.api("/x/modelos/catalogo")).data.models;
  catalogAt = Date.now();
  return catalog;
}
async function fetchGrid(ctx, m, variable, step, diff = false) {
  const key = `${m.model}/${variable}/${step}@${m.cycle}${diff ? "/cambio" : ""}`;
  if (!grids.has(key)) {
    grids.set(key, ctx.api(`/x/modelos/${m.model}/${variable}/${step}${diff ? "/cambio" : ""}`).then((r) => decodeGrid(r.data)));
    if (grids.size > 32) grids.delete(grids.keys().next().value);
  }
  try { return { key, grid: await grids.get(key) }; }
  catch (e) { grids.delete(key); throw e; }
}
/** Componentes del viento del paso para el shell: { key, bbox (centros), nx, ny, u, v }. Sin ellas, null. */
async function fetchFlow(ctx, m, step) {
  if (!WIND_UV.every((v) => m.variables[v])) return null;
  const [u, v] = await Promise.all(WIND_UV.map((x) => fetchGrid(ctx, m, x, step)));
  const g = u.grid;
  return { key: `${u.key}+v`, bbox: [g.west, g.south, g.east, g.north], nx: g.nx, ny: g.ny, u: g.values, v: v.grid.values };
}
/** El paso que toca ahora: el primero que no ha pasado hace más de hora y media. */
function nowStep(m) {
  const t = Date.now() - 90 * 60e3;
  return (m.steps.find((s) => Date.parse(s.valid_at) >= t) || m.steps.at(-1)).step_h;
}

const fmtValue = (ctx, variable, v) => {
  if (v == null) return "–";
  if (variable === "temperature_2m") return `${ctx.fmtTemp(v, 1)} ${ctx.tempUnit()}`;
  if (variable === "wind_speed_10m" || variable === "vmax_10m") return `${ctx.fmtWind(v)} ${ctx.windUnit()}`;
  if (variable === "cape_ml") return `${Math.round(v)} J/kg`;
  if (variable === "hzerocl" || variable === "snowlmt") return `${Math.round(v / 10) * 10} m`;
  if (variable === "precipitation") return `${v < 0.05 ? "0" : v.toFixed(1)} mm/h`;
  if (variable === "pressure_msl") return `${v.toFixed(1)} hPa`;
  return `${v.toFixed(0)} %`;
};
/** Una diferencia (no un valor): con signo y en las unidades del usuario (°F y km/h o nudos se escalan, no se desplazan). */
const fmtDelta = (ctx, variable, v) => {
  if (v == null) return "–";
  const sign = (x, d) => `${x > 0 ? "+" : x < 0 ? "−" : "±"}${Math.abs(x).toFixed(d)}`;
  if (variable === "temperature_2m") return `${sign(ctx.tempUnit() === "°F" ? v * 9 / 5 : v, 1)} ${ctx.tempUnit()}`;
  if (variable === "wind_speed_10m" || variable === "vmax_10m") return `${v < 0 ? "−" : "+"}${ctx.fmtWind(Math.abs(v))} ${ctx.windUnit()}`;
  if (variable === "cape_ml") return `${sign(v, 0)} J/kg`;
  if (variable === "hzerocl" || variable === "snowlmt") return `${sign(v, 0)} m`;
  if (variable === "precipitation") return `${sign(v, 1)} mm/h`;
  if (variable === "pressure_msl") return `${sign(v, 1)} hPa`;
  return `${sign(v, 0)} %`;
};
const specOf = (d) => (d.diff ? diffSpec(d.variable) : VARS[d.variable]);

let fmt = null;                     // utilidades del shell (unidades del usuario), guardadas al cargar
let last = null;                    // lo último que se pintó: los controles y el clic lo leen
let panel = null, panelCtx = null;  // contenedor de los controles y su contexto, para repintarlos tras cargar
// Lo que se ve es futuro, no una observación: se dice en la propia línea de la hora
const TAG = `<span style="padding:0 6px;border-radius:8px;background:#7a5cff33;border:1px solid #7a5cff88">predicción</span>`;

const stepOf = (d) => d.model.steps.find((s) => s.step_h === state.step);
const when = (iso) => new Date(iso).toLocaleString("es-ES", { weekday: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
// Leyenda con cada color en su valor (los umbrales no están equiespaciados); opaca para que se lea
const legendCss = (v) => {
  const lo = v.stops[0][0], hi = v.stops.at(-1)[0];
  return `linear-gradient(to right, ${v.stops.map(([x, c]) => `${cssColor([c[0], c[1], c[2], Math.max(c[3], 90)])} ${(100 * (x - lo) / (hi - lo)).toFixed(1)}%`).join(", ")})`;
};

function controlsHtml(d) {
  if (!d) return `<small class="muted">Cargando la predicción…</small>`;
  if (!d.grid) return `<small class="muted">Sin pasada todavía: la primera se descarga en la próxima hora (ICON-EU ~240 MB).</small>`;
  const m = d.model, v = specOf(d), esc = fmt.esc, i = m.steps.findIndex((s) => s.step_h === state.step);
  const step = stepOf(d), unit = { temperature_2m: fmt.tempUnit(), wind_speed_10m: fmt.windUnit(), vmax_10m: fmt.windUnit() }[d.variable] || m.variables[d.variable].unit;
  const lo = v.stops[0][0], hi = v.stops.at(-1)[0];
  const scale = d.diff ? [fmtDelta(fmt, d.variable, lo), fmtDelta(fmt, d.variable, hi)]
    : d.variable === "temperature_2m" ? [fmt.fmtTemp(lo), fmt.fmtTemp(hi)] : (d.variable === "wind_speed_10m" || d.variable === "vmax_10m")
      ? [fmt.fmtWind(lo), fmt.fmtWind(hi)] : [lo, hi];
  const prev = m.previous;
  return `<div style="display:grid;gap:6px;font-size:12px">
    <div style="display:flex;gap:6px">
      <select data-m aria-label="Modelo">${d.models.map((x) => `<option value="${esc(x.model)}" ${x.model === m.model ? "selected" : ""}>${esc(MODEL_LABEL[x.model] || x.model)}</option>`).join("")}</select>
      <select data-v aria-label="Variable">${Object.keys(VARS).filter((k) => m.variables[k]).map((k) => `<option value="${k}" ${k === d.variable ? "selected" : ""}>${esc(VARS[k].label)}</option>`).join("")}</select>
    </div>
    <input type="range" data-t min="0" max="${m.steps.length - 1}" value="${i}"
      aria-label="Hora de la predicción" aria-valuetext="${esc(step ? `+${step.step_h} h, ${when(step.valid_at)}` : "")}">
    <div data-when><b>+${state.step} h</b> · ${esc(step ? when(step.valid_at) : "")} ${TAG}</div>
    ${prev ? `<label style="display:flex;gap:6px;align-items:center"><input type="checkbox" data-d ${d.diff ? "checked" : ""}>
      Cambio desde la pasada anterior (${esc(when(prev.issued_at))})</label>` : ""}
    ${d.diffNote ? `<small class="muted">${esc(d.diffNote)}</small>` : ""}
    ${WIND_UV.every((x) => m.variables[x]) ? `<label style="display:flex;gap:6px;align-items:center"><input type="checkbox" data-f ${state.flow ? "checked" : ""}>
      Viento animado (partículas a 10 m)</label>` : ""}
    ${d.flowNote ? `<small class="muted">${esc(d.flowNote)}</small>` : ""}
    <div style="height:8px;border-radius:4px;background:${legendCss(v)}" role="img" aria-label="Escala de ${esc(v.label)}"></div>
    <div style="display:flex;justify-content:space-between"><small>${esc(String(scale[0]))}</small><small>${d.diff ? "baja ← → sube" : `${esc(unit)}${v.iso ? ` · líneas cada ${v.iso} ${esc(m.variables[d.variable].unit)}` : ""}`}</small><small>${esc(String(scale[1]))}</small></div>
    <small class="muted">${esc(MODEL_LABEL[m.model])} (~${m.resolution_km} km por celda) · pasada ${esc(when(m.issued_at))} · ${esc(m.coverage)}</small>
  </div>`;
}

/** Rehace los controles solo si cambian el modelo, la variable o la pasada (sin perder el foco); al cambiar de paso,
 *  mueve la barra y la hora, así el botón de pausa no se sustituye mientras se anima. */
function renderPanel() {
  if (!panel || !panelCtx) return;
  const sig = last?.grid ? [last.model.model, last.variable, last.model.cycle, last.diff, last.diffNote, state.flow, last.flowNote,
    fmt.tempUnit(), fmt.windUnit()].join("|")
    : String(!!last);
  if (panel.dataset.sig === sig) return syncControls();
  const active = panel.contains(document.activeElement) ? document.activeElement : null;
  const focus = active && ["data-m", "data-v", "data-t", "data-d", "data-f"].find((x) => active.hasAttribute(x));
  panel.innerHTML = controlsHtml(last);
  panel.dataset.sig = sig;
  bindControls(panel, panelCtx);
  if (focus) panel.querySelector(`[${focus}]`)?.focus();
}
function syncControls() {
  const slider = panel?.querySelector("[data-t]"), label = panel?.querySelector("[data-when]"), s = last?.grid && stepOf(last);
  if (!slider || !label || !s) return;
  slider.value = String(last.model.steps.indexOf(s));
  slider.setAttribute("aria-valuetext", `+${s.step_h} h, ${when(s.valid_at)}`);
  label.innerHTML = `<b>+${s.step_h} h</b> · ${fmt.esc(when(s.valid_at))} ${TAG}`;
}

function bindControls(el, ctx) {
  const q = (s) => el.querySelector(s);
  q("[data-m]")?.addEventListener("change", (e) => { state.model = e.target.value; state.step = null; save(); ctx.refresh(); });
  q("[data-v]")?.addEventListener("change", (e) => { state.variable = e.target.value; save(); ctx.refresh(); });
  const slider = q("[data-t]");
  slider?.addEventListener("input", () => {
    const s = last.model.steps[Number(slider.value)];
    state.step = s.step_h;
    q("[data-when]").innerHTML = `<b>+${s.step_h} h</b> · ${fmt.esc(when(s.valid_at))} ${TAG}`;
    ctx.refresh();
  });
  q("[data-d]")?.addEventListener("change", (e) => { state.diff = e.target.checked; save(); ctx.refresh(); });
  q("[data-f]")?.addEventListener("change", (e) => { state.flow = e.target.checked; save(); ctx.refresh(); });
}

/** Flecha de viento por tramos de velocidad (m/s): suave, moderado y fuerte. Apunta hacia donde sopla. */
const WIND_CLASSES = [[0, "#3fb7c9"], [8, "#f2d64b"], [14, "#e3422b"]];
const windClass = (ms) => WIND_CLASSES.reduce((c, [from], i) => (ms >= from ? i : c), 0);
function windArrow(color) {
  return () => {
    const c = document.createElement("canvas"); c.width = c.height = 32;
    const g = c.getContext("2d"); g.translate(16, 16); g.fillStyle = color; g.strokeStyle = "#000"; g.lineWidth = 1.4;
    g.beginPath(); g.moveTo(0, -14); g.lineTo(7, -3); g.lineTo(2, -3); g.lineTo(2, 14); g.lineTo(-2, 14); g.lineTo(-2, -3); g.lineTo(-7, -3);
    g.closePath(); g.fill(); g.stroke(); return c;
  };
}
/** Flechas de la rejilla de viento: una de cada `every` celdas, sin salir de unas 250. */
function windMarks(flow) {
  const { nx, ny, bbox: [w, s, e, n], u, v } = flow;
  const every = Math.max(1, Math.ceil(Math.sqrt((nx * ny) / 250)));
  const out = [];
  for (let j = 0; j < ny; j += every) {
    for (let i = 0; i < nx; i += every) {
      const k = j * nx + i, uu = u[k], vv = v[k];
      if (!Number.isFinite(uu) || !Number.isFinite(vv)) continue;
      const speed = Math.hypot(uu, vv);
      out.push({ lon: w + (e - w) * (nx > 1 ? i / (nx - 1) : 0), lat: s + (n - s) * (ny > 1 ? j / (ny - 1) : 0),
        speed, toward: (Math.atan2(uu, vv) * 180 / Math.PI + 360) % 360 });
    }
  }
  return out;
}

export default definePlugin({
  id: "modelos",
  webApi: 1,
  icons: Object.fromEntries(WIND_CLASSES.map(([, color], i) => [`wind-arrow-${i}`, windArrow(color)])),
  overlays: [{
    id: "flechas",
    label: "Flechas de viento (modelo, 10 m)",
    defaultOn: false,
    refreshMs: 30 * 60e3,
    attribution: "Open-Meteo · modelos",
    async load(ctx) {
      fmt = ctx;
      const ready = (await loadCatalog(ctx)).filter((m) => m.status === "ok");
      const m = ready.find((x) => x.model === state.model) || ready[0];
      if (!m) return [];
      const flow = await fetchFlow(ctx, m, nowStep(m));
      return flow ? windMarks(flow).map((a) => ({ ...a, model: MODEL_LABEL[m.model] || m.model })) : [];
    },
    mark: (a) => ({ lon: a.lon, lat: a.lat, icon: `wind-arrow-${windClass(a.speed)}`, rotation: a.toward,
      scale: 0.35 + Math.min(a.speed, 20) / 40, label: null }),
    pick: (a, { ui, esc, compass, fmtWind, windUnit }) => ui.show(`<b>Viento a 10 m</b>
      <dl class="kv"><dt>Velocidad</dt><dd>${esc(String(fmtWind(a.speed)))} ${esc(windUnit())}</dd>
      <dt>Sopla desde el</dt><dd>${esc(compass((a.toward + 180) % 360))} (${Math.round((a.toward + 180) % 360)}°)</dd></dl>
      <small>Predicción ${esc(a.model)}, no una medida.</small>`),
    status: (rows) => (rows.length ? `${rows.length} flechas` : null),
  }, {
    id: "prediccion",
    label: "Predicción en malla (modelos)",
    defaultOn: false,
    refreshMs: 30 * 60e3,
    attribution: (d) => d?.model?.attribution,
    async load(ctx) {
      fmt = ctx;
      const models = await loadCatalog(ctx);
      const ready = models.filter((m) => m.status === "ok");
      const m = ready.find((x) => x.model === state.model) || ready[0];
      if (!m) { last = { pending: models }; renderPanel(); return last; }
      state.model = m.model;
      if (!m.variables[state.variable]) state.variable = "temperature_2m";
      if (state.step == null || !m.steps.some((s) => s.step_h === state.step)) state.step = nowStep(m);
      let diff = state.diff && !!m.previous, diffNote = null, got;
      try { got = await fetchGrid(ctx, m, state.variable, state.step, diff); }
      catch (e) {
        if (!diff) throw e;
        diff = false; diffNote = "La pasada anterior no llega a esta hora: se muestra el valor, no el cambio.";
        got = await fetchGrid(ctx, m, state.variable, state.step);
      }
      const { key, grid } = got;
      // El viento del mismo paso; si falla, la capa sigue sin partículas
      let flow = null, flowNote = null;
      if (state.flow) {
        try { flow = await fetchFlow(ctx, m, state.step); }
        catch (e) { flowNote = `Viento animado no disponible a esta hora: ${e.message}`; }
      }
      // Precarga de los dos pasos siguientes: al animar no hay huecos
      const i = m.steps.findIndex((s) => s.step_h === state.step);
      for (const s of m.steps.slice(i + 1, i + 3)) {
        fetchGrid(ctx, m, state.variable, s.step_h, diff).catch(() => {});
        if (flow) fetchFlow(ctx, m, s.step_h).catch(() => {});
      }
      const iso = !diff && VARS[state.variable].iso ? isolines(grid, VARS[state.variable].iso) : [];
      last = { model: m, models: ready, variable: state.variable, key, grid, iso, diff, diffNote, flow, flowNote };
      renderPanel();
      return last;
    },
    raster(d) {
      if (!d.grid) return null;
      const g = d.grid, v = specOf(d), { t, lo, hi } = lut(v);
      return {
        key: d.key, opacity: 0.85,
        bbox: [g.west - g.dx / 2, g.south - g.dy / 2, g.east + g.dx / 2, g.north + g.dy / 2],
        sample(lon, lat) {
          const x = valueAt(g, lon, lat);
          if (x == null || (!d.diff && v.min != null && x < v.min)) return null;
          const i = Math.round(Math.min(1, Math.max(0, (x - lo) / (hi - lo))) * 255) * 4;
          return [t[i], t[i + 1], t[i + 2], t[i + 3]];
        },
      };
    },
    shapes: (d) => (d.iso || []).map((l) => ({ type: "line", coords: l.coords, color: VARS[d.variable].isoColor, width: 1.2 })),
    // Viento animado (webApi 1, aditivo): el shell mueve partículas con estas componentes
    flow: (d) => (state.flow ? d.flow || null : null),
    probe(lat, lon, d) {
      if (!d.grid || !fmt) return [];
      const step = stepOf(d), value = valueAt(d.grid, lon, lat);
      if (value == null) return [{ label: `Predicción ${MODEL_LABEL[d.model.model]}`, value: `fuera de su cobertura (${d.model.coverage})` }];
      if (d.diff) {
        return [{ label: `${diffSpec(d.variable).label} · ${MODEL_LABEL[d.model.model]} +${state.step} h`,
          value: `${fmtDelta(fmt, d.variable, value)} respecto a la pasada de ${when(d.model.previous.issued_at)}` }];
      }
      return [{ label: `${VARS[d.variable].label} · ${MODEL_LABEL[d.model.model]} +${state.step} h`,
        value: `${fmtValue(fmt, d.variable, value)}${step ? ` · ${when(step.valid_at)}` : ""}` }];
    },
    // Barra de tiempo común del mapa (webApi 1, aditivo): sus horas, la elegida y cómo ir a otra
    times: (d) => (d.grid ? d.model.steps.map((s) => s.valid_at) : []),
    time: (d) => (d.grid ? stepOf(d)?.valid_at : null),
    setTime(iso, d) {
      if (!d.grid) return false;
      const t = Date.parse(iso);
      const s = d.model.steps.reduce((best, x) => (Math.abs(Date.parse(x.valid_at) - t) < Math.abs(Date.parse(best.valid_at) - t) ? x : best));
      if (s.step_h === state.step) return false;
      state.step = s.step_h;
      return true;
    },
    // Modelo, pasada y plazo: la barra común del mapa los enseña junto a la hora
    status: (d) => (d.grid ? `${d.diff ? "Cambio de la predicción" : "Predicción"} ${MODEL_LABEL[d.model.model]}, pasada ${d.model.issued_at.slice(11, 13)} UTC, +${state.step} h`
      : "Predicción: sin pasada todavía"),
    controls(el, ctx) {
      fmt = ctx;
      panel = el;
      panelCtx = ctx;
      renderPanel();
    },
  }],
});

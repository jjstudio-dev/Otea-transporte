// Plugins web en tiempo de ejecución. Contrato webApi 1: docs/api/web_plugins.md
//
// Un plugin con `web: { entry: web/index.js }` en su plugin.yaml exporta por defecto:
//   definePlugin({ id, webApi: 1, widgets: [...], overlays: [...], icons: {...} })
// El shell lo importa con import() solo si su estado es `loaded`. Si falla al importarse o al pintarse,
// queda registrado (página Fuentes) y el resto de la web sigue funcionando.
import { api, compass, esc, fmtTime, qs, toast, typeLabel, WMO } from "./api.js";
import { chart, timeAxis, valueAxis } from "./charts.js";
import { fmtTemp, fmtWind, layout, loadPrefs, pagePrefs, prefs, SIZE_LABEL, tempUnit, updatePrefs, windUnit } from "./prefs.js";

export const WEB_API = 1;
/** Temas (categorías de widget) y su icono del sprite; un widget declara `category`, si no, sale del addon. */
export const TOPICS = {
  tiempo: "Tiempo", agua: "Agua", mar: "Mar", montana: "Montaña", cielo: "Cielo", aire: "Aire",
  riesgos: "Riesgos", trafico: "Tráfico y aviación", ciudad: "Ciudad", energia: "Energía", camaras: "Cámaras",
};
const FROM_PLUGIN = { weather: "tiempo", hazards: "riesgos", space: "cielo", tracking: "trafico", city: "ciudad",
                      energy: "energia", imagery: "tiempo", service: "tiempo" };
const topicOf = (w, pluginCategory) => (TOPICS[w.category] ? w.category : FROM_PLUGIN[pluginCategory] || "tiempo");
export const icon = (name, cls = "i") => `<svg class="${cls}" aria-hidden="true"><use href="icons/sprite.svg#${name}"/></svg>`;
// Nombre de país de la ubicación (geocodificación en español) → ISO 3166-1, para la cobertura por países
const COUNTRY_ISO = { "España": "ES", Spain: "ES", Andorra: "AD", Francia: "FR", France: "FR", Portugal: "PT", Suiza: "CH",
  Austria: "AT", Italia: "IT", Alemania: "DE", "Reino Unido": "GB", Marruecos: "MA" };

/** ¿Cubre la ubicación? true, false o null (no se sabe). Igual que Coverage.contains del core. */
export function covers(cov, loc) {
  if (!cov || cov.scope === "global") return true;
  if (cov.scope === "bbox" && cov.bbox) {
    const [w, s, e, n] = cov.bbox;
    return loc.lon >= w && loc.lon <= e && loc.lat >= s && loc.lat <= n;
  }
  if (cov.scope === "countries") { const iso = COUNTRY_ISO[loc.country]; return iso ? cov.countries.includes(iso) : null; }
  return true;
}

const SKELETON = `<div class="skeleton" aria-hidden="true"><i></i><i></i><i></i></div>`;
export const registry = { plugins: [], widgets: [], overlays: [], icons: {}, errors: [] };

/** Utilidades estables que reciben los plugins (no deben importar módulos internos del shell). */
export const helpers = { api, qs, esc, fmtTime, compass, toast, typeLabel, WMO, chart, timeAxis, valueAxis, icon,
  fmtTemp, fmtWind, tempUnit, windUnit, prefs };

export function definePlugin(spec) {
  if (!spec || typeof spec.id !== "string") throw new Error("definePlugin: falta id");
  if (spec.webApi !== WEB_API) throw new Error(`definePlugin(${spec.id}): webApi ${spec.webApi} no soportado (shell: ${WEB_API})`);
  return Object.freeze({ widgets: [], overlays: [], icons: {}, ...spec });
}

function reportError(id, stage, err) {
  registry.errors.push({ id, stage, error: String(err?.message || err) });
  console.warn(`plugin web ${id} (${stage}):`, err);
}

let loading = null;
/** Carga una sola vez todos los plugins web activos. Nunca lanza: los fallos quedan en registry.errors. */
export function loadWebPlugins() {
  loading ||= (async () => {
    let list = [];
    try { list = (await api("/plugins")).data.filter((p) => p.status === "loaded" && p.web_entry); }
    catch (e) { reportError("shell", "listado", e); return registry; }
    await Promise.all(list.map(async (p) => {
      try {
        const mod = await import(p.web_entry);
        const def = mod.default;
        if (!def || def.webApi !== WEB_API) throw new Error("el módulo no exporta definePlugin({webApi: 1})");
        registry.plugins.push({ id: p.id, name: p.name, def });
        for (const w of def.widgets) {
          registry.widgets.push({ plugin: p.id, ...w, id: `${p.id}.${w.id}`, topic: topicOf(w, p.category), coverage: p.coverage });
        }
        for (const o of def.overlays) registry.overlays.push({ plugin: p.id, ...o, id: `${p.id}.${o.id}` });
        for (const [name, make] of Object.entries(def.icons)) registry.icons[name] = make;
      } catch (e) { reportError(p.id, "carga", e); }
    }));
    registry.widgets.sort((a, b) => (a.order ?? 50) - (b.order ?? 50));
    return registry;
  })();
  return loading;
}

/** Widgets que declaran una página (sin `pages`: el Panel). */
export const widgetsFor = (reg, page) => reg.widgets.filter((w) => (w.pages || ["panel"]).includes(page));
/** Widgets de un tema (página `tema-<id>`): todos los de esa categoría, estén o no en otras páginas. */
export const widgetsOfTopic = (reg, page) => reg.widgets.filter((w) => `tema-${w.topic}` === page);
/** Temas con algún widget de un addon activo, en el orden de TOPICS. */
export const availableTopics = (reg) => Object.keys(TOPICS).filter((t) => reg.widgets.some((w) => w.topic === t));

const SIZE_ORDER = ["s", "m", "l"];

/** Pinta los widgets de una página en `container`, en el orden y tamaño de las preferencias.
 *  Cada widget en su tarjeta; un fallo no rompe los demás. */
export async function renderWidgets(container, page, ctx, select = widgetsFor) {
  const [reg] = await Promise.all([loadWebPlugins(), loadPrefs()]);
  // Un addon fuera de su cobertura no se pinta para esta ubicación; Ajustes → Addons lo explica
  const all = select(reg, page).filter((w) => !ctx.location || covers(w.coverage, ctx.location) !== false);
  const mine = layout(all, page);
  const rerender = () => { container.innerHTML = ""; return renderWidgets(container, page, ctx, select); };
  for (const w of mine) {
    const card = document.createElement("div");
    card.className = `card span-${w.span}`;
    card.dataset.widget = w.id;
    card.dataset.cat = w.topic;
    card.innerHTML = `<header class="card-h"><span class="badge-ico" title="${esc(TOPICS[w.topic])}">${icon(w.topic)}</span>
      <h2>${esc(w.title || w.id)}</h2><div class="card-tools"><button type="button" class="icon-btn sm" data-menu
        aria-haspopup="menu" aria-label="Opciones de ${esc(w.title || w.id)}">${icon("mas")}</button></div></header>
      <div class="widget-body muted" aria-busy="true">${SKELETON}</div>`;
    container.appendChild(card);
    card.querySelector("[data-menu]").addEventListener("click", (e) => {
      e.stopPropagation();
      cardMenu(e.currentTarget, w, page, all, rerender);
    });
    lazy(card, () => paint(w, card.querySelector(".widget-body"), ctx));
  }
  return mine.length;
}

/** Pinta un widget; si declara `refreshMs`, lo repinta mientras se vea y la pestaña esté visible. */
function paint(w, body, ctx) {
  const run = () => Promise.resolve().then(() => w.render(body, { ...helpers, ...ctx }))
    .then(() => { body.classList.remove("muted"); body.removeAttribute("aria-busy"); })
    .catch((e) => {
      reportError(w.plugin, `widget ${w.id}`, e);
      body.removeAttribute("aria-busy");
      body.innerHTML = `<span class="err">Error: ${esc(e.message)}</span>`;
    });
  run();
  if (w.refreshMs >= 30000) {
    timers.add(setInterval(() => { if (!document.hidden && body.isConnected) run(); }, w.refreshMs));
  }
}

// Widgets perezosos: se pintan al acercarse a la pantalla, así una página larga no pide todo de golpe
const timers = new Set();
const observer = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    observer.unobserve(e.target);
    e.target._paint?.();
  }
}, { rootMargin: "400px 0px" }) : null;

function lazy(card, fn) {
  if (!observer) { fn(); return; }
  card._paint = fn;
  observer.observe(card);
}

/** Para los refrescos de los widgets de la página anterior (lo llama el shell al cambiar de página). */
export function stopWidgetTimers() {
  for (const t of timers) clearInterval(t);
  timers.clear();
}

/** Menú ⋯ de una tarjeta: tamaño, mover, ocultar y personalizar. Guarda en /v1/prefs. */
function cardMenu(anchor, w, page, all, rerender) {
  document.querySelector(".menu-pop")?.remove();
  const ordered = layout(all, page, { includeHidden: true }).map((x) => x.id);
  const idx = ordered.indexOf(w.id);
  const cur = pagePrefs(page).size[w.id] || null;
  const curIdx = cur ? SIZE_ORDER.indexOf(cur) : (w.span >= 12 ? 2 : w.span >= 6 ? 1 : 0);
  const items = [
    ["subir", "Mover antes", idx > 0, () => swap(-1)],
    ["bajar", "Mover después", idx < ordered.length - 1, () => swap(1)],
    ["plus", `Más grande${curIdx < 2 ? ` (${SIZE_LABEL[SIZE_ORDER[curIdx + 1]].toLowerCase()})` : ""}`, curIdx < 2, () => size(1)],
    ["menos", `Más pequeño${curIdx > 0 ? ` (${SIZE_LABEL[SIZE_ORDER[curIdx - 1]].toLowerCase()})` : ""}`, curIdx > 0, () => size(-1)],
    ["cerrar", "Ocultar de esta página", true, hide],
    ["ajustes", "Personalizar páginas…", true, () => { location.hash = "#ajustes/paginas"; }],
  ];
  const pop = document.createElement("div");
  pop.className = "menu-pop";
  pop.setAttribute("role", "menu");
  pop.innerHTML = items.map(([ico, label, enabled], i) => `<button type="button" role="menuitem" data-i="${i}"
    ${enabled ? "" : "disabled"}>${icon(ico)}<span>${esc(label)}</span></button>`).join("");
  document.body.appendChild(pop);
  const r = anchor.getBoundingClientRect();
  pop.style.top = `${r.bottom + window.scrollY + 4}px`;
  pop.style.left = `${Math.max(8, Math.min(r.right + window.scrollX - pop.offsetWidth, window.innerWidth - pop.offsetWidth - 8))}px`;
  pop.querySelector("button:not([disabled])")?.focus();
  const close = () => { pop.remove(); document.removeEventListener("click", close); };
  setTimeout(() => document.addEventListener("click", close), 0);
  pop.addEventListener("keydown", (e) => { if (e.key === "Escape") { close(); anchor.focus(); } });
  pop.querySelectorAll("button[data-i]").forEach((b) => b.addEventListener("click", async () => {
    close();
    try { await items[+b.dataset.i][3](); } catch (e) { toast(`No se pudo guardar: ${e.message}`); }
  }));

  async function save(fn) {
    await updatePrefs((p) => { p.pages[page] ||= { order: [], hidden: [], size: {} }; fn(p.pages[page]); });
    await rerender();
  }
  function swap(d) {
    return save((pp) => { const o = [...ordered]; [o[idx], o[idx + d]] = [o[idx + d], o[idx]]; pp.order = o; });
  }
  function size(d) { return save((pp) => { pp.size[w.id] = SIZE_ORDER[curIdx + d]; }); }
  function hide() {
    return save((pp) => { pp.hidden = [...new Set([...pp.hidden, w.id])]; })
      .then(() => toast(`«${w.title}» oculto. Vuelve a mostrarlo en Ajustes → Páginas.`, 5000));
  }
}

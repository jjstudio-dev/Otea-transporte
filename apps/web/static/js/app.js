import { api, esc, qs, store, toast } from "./api.js";
import { disposeCharts } from "./charts.js";
import { renderEvents } from "./pages/events.js";
import { renderHistory } from "./pages/history.js";
import { renderPanel } from "./pages/panel.js";
import { renderRisks } from "./pages/risks.js";
import { renderSettings } from "./pages/settings.js";
import { renderSheet } from "./pages/sheet.js";
import { renderTopic, TOPIC_INFO } from "./pages/topic.js";
import { availableTopics, loadWebPlugins, stopWidgetTimers, TOPICS } from "./plugins.js";
import { loadPrefs } from "./prefs.js";
import { icon, renderTabs } from "./ui.js";

// Riesgos: lo que está cerca de la ubicación y, en otra pestaña, España y el mundo (la antigua página Eventos)
const renderRiesgos = (view, app, sub) => renderTabs(view, app, "riesgos", [
  { id: "cerca", label: "Cerca", icon: "lugar", render: renderRisks },
  { id: "mundo", label: "España y mundo", icon: "mapa", render: renderEvents },
], sub);

const PAGES = { panel: renderPanel, lugar: renderSheet, riesgos: renderRiesgos, tema: renderTopic, clima: renderHistory,
  ajustes: renderSettings };
// Hashes de antes de la reorganización (enlaces guardados y del mapa)
const ALIASES = { ficha: "lugar", historial: "clima", eventos: "riesgos/mundo", fuentes: "ajustes/fuentes" };
export const app = { locations: [], location: null };

async function loadLocations() {
  app.locations = (await api("/locations")).data;
  const saved = store.get("dt.location");
  app.location = app.locations.find((l) => l.id === saved) || app.locations[0] || null;
  const sel = document.getElementById("locSelect");
  sel.innerHTML = app.locations.length
    ? app.locations.map((l) => `<option value="${esc(l.id)}">${esc(l.name)}${l.admin1 ? " · " + esc(l.admin1) : ""}</option>`).join("")
    : `<option value="">Sin ubicaciones</option>`;
  if (app.location) sel.value = app.location.id;
}

export async function addLocation(place) {
  const body = { name: place.name, lat: place.lat, lon: place.lon, country: place.country, admin1: place.admin1,
                 timezone: place.timezone || "UTC" };
  const loc = (await api("/locations", { method: "POST", body: JSON.stringify(body) })).data;
  store.set("dt.location", loc.id);
  toast(`Añadida ${loc.name}. Descargando previsión y el histórico desde 1940 en segundo plano…`, 6000);
  await loadLocations();
  route();
}

export async function deleteLocation(id) {
  await api(`/locations/${id}`, { method: "DELETE" });
  store.set("dt.location", null);
  await loadLocations();
  route();
}

function setupSearch() {
  const input = document.getElementById("search");
  const box = document.getElementById("searchResults");
  let timer;
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) { box.hidden = true; return; }
    timer = setTimeout(async () => {
      try {
        const res = (await api("/geocode" + qs({ q }))).data;
        box.innerHTML = res.length ? res.map((r, i) =>
          `<div data-i="${i}"><b>${esc(r.name)}</b> <small>${esc([r.admin1, r.country].filter(Boolean).join(", "))}
           · ${r.lat.toFixed(2)}, ${r.lon.toFixed(2)}</small></div>`).join("") : `<div class="muted">Sin resultados</div>`;
        box.hidden = false;
        box.querySelectorAll("[data-i]").forEach((el) => el.addEventListener("click", async () => {
          box.hidden = true; input.value = "";
          try { await addLocation(res[+el.dataset.i]); } catch (e) { toast("No se pudo añadir: " + e.message); }
        }));
      } catch (e) { toast("Búsqueda: " + e.message); }
    }, 300);
  });
  document.addEventListener("click", (e) => { if (!box.contains(e.target) && e.target !== input) box.hidden = true; });
}

// Interruptor de tema (js/theme.js): automático → claro → oscuro. Las gráficas leen los colores al crearse,
// así que la página se vuelve a pintar.
const THEME_LABEL = { auto: "automático", light: "claro", dark: "oscuro" };
const THEME_ICON = { auto: "auto", light: "sol", dark: "luna" };
function setupTheme() {
  const btn = document.getElementById("themeBtn");
  const show = (mode) => {
    btn.title = `Tema: ${THEME_LABEL[mode]}`;
    btn.querySelector("use").setAttribute("href", `icons/sprite.svg#${THEME_ICON[mode]}`);
  };
  show(window.dtTheme.get());
  btn.addEventListener("click", () => { window.dtTheme.next(); route(); });
  window.addEventListener("dt:theme", (e) => show(e.detail));
}

// Menú «Temas»: los temas que aportan los addons activos (se generan de la `category` de sus widgets)
function setupTopics() {
  const link = document.getElementById("topicsLink");
  link.addEventListener("click", async (e) => {
    e.preventDefault();
    if (document.querySelector(".menu-pop.topics")) { document.querySelector(".menu-pop.topics").remove(); return; }
    document.querySelector(".menu-pop")?.remove();
    const topics = availableTopics(await loadWebPlugins());
    const pop = document.createElement("div");
    pop.className = "menu-pop topics";
    pop.setAttribute("role", "menu");
    pop.innerHTML = topics.map((t) => `<a role="menuitem" href="#tema/${t}" data-cat="${t}">${icon(t)}
      <span><b>${esc(TOPICS[t])}</b><small>${esc(TOPIC_INFO[t] || "")}</small></span></a>`).join("")
      || `<div class="muted" style="padding:8px">Ningún addon aporta temas.</div>`;
    document.body.appendChild(pop);
    const r = link.getBoundingClientRect(), mobile = window.innerWidth <= 700;
    pop.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - pop.offsetWidth - 8))}px`;
    pop.style.top = mobile ? `${r.top + window.scrollY - pop.offsetHeight - 6}px` : `${r.bottom + window.scrollY + 6}px`;
    pop.querySelector("a")?.focus();
    const close = (ev) => { if (!pop.contains(ev.target) || ev.target.closest("a")) { pop.remove(); document.removeEventListener("click", close); } };
    setTimeout(() => document.addEventListener("click", close), 0);
    pop.addEventListener("keydown", (ev) => { if (ev.key === "Escape") { pop.remove(); link.focus(); } });
  });
}

async function route() {
  const path = (location.hash || "#panel").slice(1).split("?")[0];
  const [page, sub] = path.split("/");
  if (ALIASES[page]) { location.replace(`#${ALIASES[page]}`); return; }
  const render = PAGES[page] || renderPanel;
  document.querySelectorAll("#tabs a").forEach((a) => {
    const on = a.getAttribute("href") === "#" + (PAGES[page] ? page : "panel");
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  disposeCharts();
  stopWidgetTimers();
  const view = document.getElementById("view");
  view.innerHTML = `<div class="empty">Cargando…</div>`;
  try { await render(view, app, sub); }
  catch (e) {
    view.innerHTML = `<div class="card" role="alert"><b class="err">Error:</b> ${esc(e.message)}
      <p><button id="retry">Reintentar</button></p></div>`;
    view.querySelector("#retry").addEventListener("click", route);
    console.error(e);
  }
}

app.addLocation = addLocation;
app.reloadLocations = loadLocations;
app.deleteLocation = deleteLocation;

document.getElementById("locSelect").addEventListener("change", (e) => {
  app.location = app.locations.find((l) => l.id === e.target.value) || null;
  store.set("dt.location", app.location?.id);
  route();
});
window.addEventListener("hashchange", route);
setupSearch();
setupTheme();
setupTopics();
// "Salir" solo tiene sentido con autenticación obligatoria (fuera de loopback)
api("/auth/status").then((r) => { document.getElementById("logoutLink").hidden = !r.data.auth_enabled; }).catch(() => {});
Promise.all([loadLocations(), loadPrefs()]).then(route).catch((e) => toast("API no disponible: " + e.message));

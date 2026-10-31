// Modo emergencia: lo esencial en una página ligera que también funciona sin conexión (sw.js).
// Avisos cerca, teléfonos, servicios cercanos de la ficha de ciudad, kit de emergencia y la hora del último dato.
import { api, esc, store } from "../js/api.js";
import { servicesHtml } from "../js/services.js";

const KIT = ["Agua: 3 litros por persona y día, para 3 días", "Comida que no necesite cocinar", "Linterna y pilas",
  "Radio a pilas o de dinamo", "Batería externa cargada para el móvil", "Botiquín y medicinas habituales",
  "Copia de documentos (DNI, seguros) en bolsa estanca", "Algo de dinero en efectivo", "Silbato",
  "Ropa de abrigo y manta térmica", "Llaves de repuesto", "Plan: dónde reunirse y a quién avisar"];
const PHONES_ES = [["112", "Emergencias (toda la UE)"], ["091", "Policía Nacional"], ["062", "Guardia Civil"],
  ["061", "Urgencias sanitarias (según comunidad)"]];
const LEVEL = { red: "rojo", orange: "naranja", yellow: "amarillo" };
const SAVED = "otea.v2.emergency.at";
let offlineHit = false;

const phoneLink = (p) => `<a href="tel:${esc(p.replace(/\s/g, ""))}">${esc(p)}</a>`;

async function load(path) {
  try { const response = await api(path); if (response.meta?.offline) offlineHit = true; return response.data; } catch (e) { return { error: e.message }; }
}

async function render() {
  offlineHit = false;
  const view = document.getElementById("view");
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  const locs = await load("/locations");
  const list = Array.isArray(locs) ? locs : [];
  const loc = list.find((l) => l.id === store.get("otea.v2.location", store.get("dt.location"))) || list[0];
  const [near, sheet] = await Promise.all([load("/nearby"), loc ? load(`/x/city-info/${encodeURIComponent(loc.id)}`) : null]);
  const online = navigator.onLine && !near?.error && !offlineHit;
  if (online && !near.error) store.set(SAVED, new Date().toISOString());
  const savedAt = store.get(SAVED);
  const items = near?.items || [];
  const services = servicesHtml(sheet?.services);
  const kitDone = store.get("dt.emergency.kit", []);
  view.innerHTML = `<div class="grid">
    <div class="card emergency-status ${online ? "" : "offline"}" role="status">
      ${online ? `<b>Conectado.</b> Datos de ahora mismo.` : `<b>Sin conexión.</b> Datos guardados ${savedAt
        ? `el ${esc(new Date(savedAt).toLocaleString("es-ES", { weekday: "short", hour: "2-digit", minute: "2-digit" }))}` : "(ninguno todavía)"}.`}
      Ante un peligro inmediato, llama al <a href="tel:112"><b>112</b></a>.</div>
    <div class="card span-6"><h2>Avisos cerca ${loc ? `de ${esc(loc.name)}` : ""}</h2>
      ${items.length ? `<ul class="list">${items.map((it) => `<li><span class="dot ${it.level}"></span> <b>${esc(it.title)}</b>
        <div class="muted">${esc(LEVEL[it.level] || it.level)}${it.distance_km != null ? ` · ${Math.round(it.distance_km)} km` : ""}
        ${it.detail ? ` · ${esc(it.detail)}` : ""}</div></li>`).join("")}</ul>`
        : `<div class="muted">${near?.error ? "No se pudieron cargar los avisos." : "Sin avisos ni alertas cerca."}</div>`}</div>
    <div class="card span-6"><h2>Teléfonos</h2><ul class="list emergency-phones">
      ${PHONES_ES.map(([n, t]) => `<li>${phoneLink(n)} <span class="muted">${esc(t)}</span></li>`).join("")}</ul>
      <p class="attr">Fuera de España, el 112 funciona en toda la UE. Sigue siempre las indicaciones de Protección Civil y de ES-Alert.</p></div>
    <div class="card"><h2>Servicios cercanos</h2>
      ${services ? `<div class="emergency-services">${services}</div>` : `<div class="muted">${!sheet || sheet.error
          ? "Activa el addon city-info para ver hospitales, bomberos, farmacias y puntos de encuentro."
          : "Aún no hay servicios cercanos: OpenStreetMap no respondió al preparar la ficha y se reintenta cada día."}</div>`}</div>
    <div class="card"><h2>Kit de emergencia <span class="right muted" id="kitCount"></span></h2>
      <div class="emergency-kit">${KIT.map((k, i) => `<label class="switch row"><input type="checkbox" data-kit="${i}" ${kitDone.includes(i) ? "checked" : ""}>
        <span>${esc(k)}</span></label>`).join("")}</div>
      <p class="attr">Lista orientativa. Se guarda en este dispositivo.</p></div>
  </div>`;
  const count = () => { view.querySelector("#kitCount").textContent = `${store.get("dt.emergency.kit", []).length} de ${KIT.length}`; };
  view.querySelectorAll("[data-kit]").forEach((c) => c.addEventListener("change", () => {
    store.set("dt.emergency.kit", [...view.querySelectorAll("[data-kit]:checked")].map((x) => +x.dataset.kit));
    count();
  }));
  count();
}

window.addEventListener("online", render);
window.addEventListener("offline", render);
render();

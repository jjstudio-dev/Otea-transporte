// Página Ajustes: todo lo que se configura de la instancia, en apartados (#ajustes/<id>).
// Ubicaciones y Páginas guardan en el servidor (PATCH /locations, /v1/prefs); el tema es por dispositivo.
import { api, esc, store, toast } from "../api.js";
import { covers, loadWebPlugins, TOPICS, widgetsFor } from "../plugins.js";
import { layout, loadPrefs, prefs, SIZE_LABEL, updatePrefs } from "../prefs.js";
import { MAP3D_DEFAULTS } from "../terrain.js";
import { icon, renderTabs } from "../ui.js";
import { renderSources } from "./sources.js";

// La edición Pages (pages/boot.js) lo marca: no hay servidor, así que solo vale lo que se guarda en el navegador
const IS_PAGES = document.documentElement.dataset.edition === "pages";
// Cartel de lo que necesita servidor: se ve, pero no se puede usar en la edición Pages
const locked = (what) => `<div class="card banner warn" role="note" style="margin-bottom:16px">${icon("ajustes")}
  <b>Bloqueado en la edición web.</b> ${what} es solo para una <b>instalación personal</b> de Otea (con servidor propio),
  no para Pages. Aquí no se puede cambiar nada.</div>`;
const THEMES = [["auto", "Automático (como el sistema)", "auto"], ["light", "Claro", "sol"], ["dark", "Oscuro", "luna"]];
// Páginas con widgets configurables: clave de `pages` en los widgets → nombre en la web
export const WIDGET_PAGES = { panel: "Panel", ficha: "Lugar", riesgos: "Riesgos" };
const LEVELS = { yellow: "Amarillo o más", orange: "Naranja o más", red: "Solo rojo" };

const head = (ico, title, right = "") => `<header class="card-h"><span class="badge-ico">${icon(ico)}</span><h2>${esc(title)}</h2>${right}</header>`;
const saved = () => toast("Guardado", 1500);
const fail = (e) => toast(`No se pudo guardar: ${e.message}`, 5000);

// ---------------------------------------------------------------- Ubicaciones
function locations(el, app) {
  const rows = app.locations.map((l, i) => `<tr data-id="${esc(l.id)}">
      <td><input class="loc-name" value="${esc(l.name)}" maxlength="120" aria-label="Nombre de ${esc(l.name)}">
        <div class="muted">${esc([l.admin1, l.country].filter(Boolean).join(", "))} · ${l.lat.toFixed(3)}, ${l.lon.toFixed(3)}</div></td>
      <td><input class="loc-radius" type="number" min="10" max="3000" step="10" value="${l.watch_radius_km}" style="width:90px"
        aria-label="Radio de vigilancia de ${esc(l.name)}"> km</td>
      <td>${i === 0 ? `<span class="pill">principal</span>` : ""}</td>
      <td style="text-align:right;white-space:nowrap">
        <button type="button" class="icon-btn sm" data-move="-1" ${i === 0 ? "disabled" : ""} aria-label="Subir">${icon("subir")}</button>
        <button type="button" class="icon-btn sm" data-move="1" ${i === app.locations.length - 1 ? "disabled" : ""} aria-label="Bajar">${icon("bajar")}</button>
        <button type="button" class="danger" data-del>Eliminar</button></td></tr>`).join("");
  el.innerHTML = `<div class="grid"><div class="card">${head("lugar", "Mis ubicaciones")}
    <p class="muted">Lo que vigila este dash. La primera es la principal. El <b>radio de vigilancia</b> marca hasta dónde se buscan
      avisos y eventos alrededor de cada una. Añade más con el buscador de arriba.</p>
    ${app.locations.length ? `<div style="overflow-x:auto"><table aria-label="Ubicaciones"><thead><tr><th>Nombre</th>
      <th>Radio de vigilancia</th><th></th><th></th></tr></thead><tbody>${rows}</tbody></table></div>`
      : `<div class="empty">Aún no hay ubicaciones. Busca la tuya arriba.</div>`}
  </div></div>`;
  const patch = async (id, body) => {
    try { await api(`/locations/${id}`, { method: "PATCH", body: JSON.stringify(body) }); saved(); } catch (e) { fail(e); }
  };
  el.querySelectorAll("tr[data-id]").forEach((tr) => {
    const id = tr.dataset.id, loc = app.locations.find((l) => l.id === id);
    tr.querySelector(".loc-name").addEventListener("change", async (e) => {
      if (!e.target.value.trim()) return;
      await patch(id, { name: e.target.value.trim() });
      loc.name = e.target.value.trim();
      await app.reloadLocations();
    });
    tr.querySelector(".loc-radius").addEventListener("change", async (e) => {
      const km = Math.max(10, Math.min(3000, Math.round(+e.target.value || 0)));
      e.target.value = km;
      await patch(id, { watch_radius_km: km });
      loc.watch_radius_km = km;
    });
    tr.querySelectorAll("[data-move]").forEach((b) => b.addEventListener("click", async () => {
      const list = [...app.locations], i = list.indexOf(loc), j = i + Number(b.dataset.move);
      [list[i], list[j]] = [list[j], list[i]];
      try {
        await Promise.all(list.map((l, k) => api(`/locations/${l.id}`, { method: "PATCH", body: JSON.stringify({ sort_order: k }) })));
        saved();
      } catch (e) { fail(e); }
      await app.reloadLocations();
      locations(el, app);
    }));
    tr.querySelector("[data-del]").addEventListener("click", () => {
      if (confirm(`¿Eliminar ${loc.name}? Se quita de la vigilancia; los datos ya guardados se conservan.`)) app.deleteLocation(id);
    });
  });
}

// ---------------------------------------------------------------- Páginas (widgets y bloques del Panel)
async function pages(el) {
  const [reg] = await Promise.all([loadWebPlugins(), loadPrefs()]);
  const p = prefs().panel;
  const section = (page, label) => {
    const list = layout(widgetsFor(reg, page), page, { includeHidden: true });
    if (!list.length) return "";
    return `<div class="card span-6" data-page="${page}">${head(page === "panel" ? "panel" : page === "ficha" ? "lugar" : "riesgos", label,
        `<span class="muted">${list.filter((w) => !w.hidden).length} de ${list.length} visibles</span>`)}
      <ol class="wlist">${list.map((w) => `<li draggable="true" data-id="${esc(w.id)}" class="${w.hidden ? "off" : ""}" data-cat="${w.topic}">
        <span class="grip" aria-hidden="true">${icon("arrastrar")}</span>
        <span class="badge-ico sm">${icon(w.topic)}</span>
        <span class="wname"><b>${esc(w.title || w.id)}</b><small>${esc(TOPICS[w.topic])} · ${esc(w.plugin)}${w.description ? ` · ${esc(w.description)}` : ""}</small></span>
        <select data-size aria-label="Tamaño de ${esc(w.title)}">${Object.entries(SIZE_LABEL).map(([k, t]) =>
          `<option value="${k}" ${(w.size || "") === k ? "selected" : ""}>${t}</option>`).join("")}
          <option value="" ${w.size ? "" : "selected"}>Por defecto</option></select>
        <button type="button" class="icon-btn sm" data-move="-1" aria-label="Subir">${icon("subir")}</button>
        <button type="button" class="icon-btn sm" data-move="1" aria-label="Bajar">${icon("bajar")}</button>
        <label class="switch"><input type="checkbox" data-show ${w.hidden ? "" : "checked"}><span>Visible</span></label>
      </li>`).join("")}</ol></div>`;
  };
  el.innerHTML = `<div class="grid">
    <div class="card span-6">${head("panel", "Bloques del Panel")}
      <label class="switch row"><input type="checkbox" id="pNearby" ${p.nearby_enabled ? "checked" : ""}>
        <span><b>Lo importante cerca</b> arriba del todo: avisos y alertas alrededor de tus ubicaciones</span></label>
      <div class="row" style="margin:6px 0 12px 28px">
        <label>Máximo <input type="number" id="pNearbyMax" min="1" max="20" value="${p.nearby_max}" style="width:70px"> tarjetas</label>
        <label>Desde <select id="pNearbyLevel">${Object.entries(LEVELS).map(([k, t]) => `<option value="${k}" ${k === p.nearby_min_level ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      </div>
      <label class="switch row"><input type="checkbox" id="pWorld" ${p.world_enabled ? "checked" : ""}>
        <span><b>España y mundo</b>, plegable al final: grandes terremotos, ciclones, clima espacial</span></label>
      <label class="switch row" style="margin-top:12px"><input type="checkbox" id="pDigest" ${p.digest_enabled ? "checked" : ""}>
        <span><b>Parte de hoy</b>: el tiempo del día, los avisos cerca y lo destacado del mundo, arriba del Panel</span></label>
      <div class="row" style="margin:6px 0 0 28px"><label>Desde las <input type="time" id="pDigestTime" value="${p.digest_time}"></label></div>
    </div>
    ${Object.entries(WIDGET_PAGES).map(([k, v]) => section(k, v)).join("")}
    <p class="attr" style="grid-column:1/-1">Arrastra para ordenar o usa ↑ ↓. También puedes hacerlo desde el menú ⋯ de cada tarjeta.
      ${IS_PAGES ? "Se guarda en este navegador." : "Se guarda en el servidor: lo verás igual en el móvil y en el PC."}</p>
  </div>`;

  const savePanel = () => updatePrefs((x) => {
    x.panel.nearby_enabled = el.querySelector("#pNearby").checked;
    x.panel.nearby_max = Math.max(1, Math.min(20, +el.querySelector("#pNearbyMax").value || 6));
    x.panel.nearby_min_level = el.querySelector("#pNearbyLevel").value;
    x.panel.world_enabled = el.querySelector("#pWorld").checked;
    x.panel.digest_enabled = el.querySelector("#pDigest").checked;
    x.panel.digest_time = el.querySelector("#pDigestTime").value || "08:00";
  }).then(saved, fail);
  ["#pNearby", "#pNearbyMax", "#pNearbyLevel", "#pWorld", "#pDigest", "#pDigestTime"].forEach((s) => el.querySelector(s).addEventListener("change", savePanel));

  el.querySelectorAll("[data-page]").forEach((card) => {
    const page = card.dataset.page, ol = card.querySelector("ol");
    const save = () => updatePrefs((x) => {
      const items = [...ol.children];
      x.pages[page] = {
        order: items.map((li) => li.dataset.id),
        hidden: items.filter((li) => !li.querySelector("[data-show]").checked).map((li) => li.dataset.id),
        size: Object.fromEntries(items.map((li) => [li.dataset.id, li.querySelector("[data-size]").value]).filter(([, v]) => v)),
      };
    }).then(() => { saved(); pages(el); }, fail);
    ol.addEventListener("change", save);
    ol.querySelectorAll("[data-move]").forEach((b) => b.addEventListener("click", () => {
      const li = b.closest("li");
      if (+b.dataset.move < 0 && li.previousElementSibling) li.previousElementSibling.before(li);
      else if (+b.dataset.move > 0 && li.nextElementSibling) li.nextElementSibling.after(li);
      else return;
      save();
    }));
    let dragged = null;
    ol.addEventListener("dragstart", (e) => { dragged = e.target.closest("li"); dragged?.classList.add("dragging"); });
    ol.addEventListener("dragend", () => { dragged?.classList.remove("dragging"); dragged = null; save(); });
    ol.addEventListener("dragover", (e) => {
      e.preventDefault();
      const over = e.target.closest("li");
      if (!dragged || !over || over === dragged) return;
      const r = over.getBoundingClientRect();
      (e.clientY < r.top + r.height / 2 ? over.before.bind(over) : over.after.bind(over))(dragged);
    });
  });
}

// ---------------------------------------------------------------- Apariencia
async function appearance(el) {
  await loadPrefs();
  const d = prefs().display, cur = window.dtTheme.get();
  const map3d = { ...MAP3D_DEFAULTS, ...store.get("dt.map3d", {}) };
  const radios = (name, opts, value) => `<div class="choice" role="radiogroup" aria-label="${name}">${opts.map(([id, label, ico]) =>
    `<label class="choice-item"><input type="radio" name="${name}" value="${id}" ${id === value ? "checked" : ""}>${ico ? icon(ico) : ""}<span>${label}</span></label>`).join("")}</div>`;
  el.innerHTML = `<div class="grid">
    <div class="card span-6">${head("auto", "Tema")}${radios("theme", THEMES, cur)}
      <p class="attr">El tema se guarda en este dispositivo: el móvil puede ir en oscuro y el PC en claro.</p></div>
    <div class="card span-6">${head("tiempo", "Unidades y hora")}
      <h3 class="sub">Temperatura</h3>${radios("temperature", [["c", "°C"], ["f", "°F"]], d.temperature)}
      <h3 class="sub">Viento</h3>${radios("wind", [["kmh", "km/h"], ["ms", "m/s"], ["kn", "nudos"]], d.wind)}
      <h3 class="sub">Hora</h3>${radios("time", [["local", "Local de cada ubicación"], ["utc", "UTC"]], d.time)}
      <h3 class="sub">Densidad</h3>${radios("density", [["comfortable", "Cómoda"], ["compact", "Compacta"]], d.density)}
      <p class="attr">Se guardan en el servidor para toda la instancia.</p></div>
    <div class="card span-6">${head("mapa", "Mapa 3D")}
      <h3 class="sub">Calidad</h3>${radios("quality", [["battery", "Ahorro de batería"], ["balanced", "Equilibrada"],
        ["max", "Máxima"]], map3d.quality)}
      <label class="switch row" style="margin-top:12px"><input type="checkbox" id="m3Terrain" ${map3d.terrain ? "checked" : ""}>
        <span><b>Relieve</b> (montañas en 3D; necesita el addon terrain)</span></label>
      <div class="row" style="margin:6px 0 0 28px"><label>Exageración del relieve
        <input type="range" id="m3Exag" min="1" max="3" step="0.25" value="${map3d.exaggeration}">
        <output id="m3ExagOut">${map3d.exaggeration}×</output></label></div>
      <p class="attr">Se guarda en este dispositivo: un móvil puede ir en ahorro y el PC en máxima. Se aplica al abrir el mapa.</p></div>
  </div>`;
  el.querySelectorAll("input[name=theme]").forEach((r) => r.addEventListener("change", () => window.dtTheme.set(r.value)));
  const save3d = (patch) => { store.set("dt.map3d", { ...MAP3D_DEFAULTS, ...store.get("dt.map3d", {}), ...patch }); saved(); };
  el.querySelectorAll("input[name=quality]").forEach((r) => r.addEventListener("change", () => save3d({ quality: r.value })));
  el.querySelector("#m3Terrain").addEventListener("change", (e) => save3d({ terrain: e.target.checked }));
  el.querySelector("#m3Exag").addEventListener("input", (e) => { el.querySelector("#m3ExagOut").textContent = `${e.target.value}×`; });
  el.querySelector("#m3Exag").addEventListener("change", (e) => save3d({ exaggeration: Number(e.target.value) }));
  for (const name of ["temperature", "wind", "time", "density"]) {
    el.querySelectorAll(`input[name=${name}]`).forEach((r) => r.addEventListener("change", () =>
      updatePrefs((x) => { x.display[name] = r.value; }).then(saved, fail)));
  }
}

// ---------------------------------------------------------------- Addons
const STATUS = { loaded: ["ok", "activo"], disabled: ["", "desactivado"], needs_key: ["warn", "falta la key"],
  needs_dependency: ["warn", "faltan librerías"], needs_device: ["warn", "falta el dispositivo"], error: ["err", "error"] };
function settingInput(key, spec, value) {
  const id = `set-${key}`;
  const unit = spec.unit ? `<span class="muted">${esc(spec.unit)}</span>` : "";
  let input;
  if (spec.type === "bool") input = `<input type="checkbox" id="${id}" data-k="${key}" ${value ? "checked" : ""}>`;
  else if (spec.type === "enum") input = `<select id="${id}" data-k="${key}">${Object.entries(spec.options || {}).map(([v, t]) =>
    `<option value="${esc(v)}" ${v === value ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
  else if (spec.type === "numbers") input = (value || []).map((v, i) => `<input type="number" step="any" style="width:80px"
    data-k="${key}" data-i="${i}" value="${v}" aria-label="${esc(spec.label)} ${i + 1}">`).join(" ");
  else if (spec.type === "string") input = `<input id="${id}" data-k="${key}" value="${esc(value ?? "")}">`;
  else input = `<input type="number" step="${spec.type === "integer" ? 1 : "any"}" id="${id}" data-k="${key}" value="${value ?? ""}"
    ${spec.min != null ? `min="${spec.min}"` : ""} ${spec.max != null ? `max="${spec.max}"` : ""} style="width:110px">`;
  return `<div class="set-row"><label for="${id}">${esc(spec.label)}</label><div class="row">${input} ${unit}</div>
    ${spec.help ? `<small class="muted">${esc(spec.help)}</small>` : ""}</div>`;
}

async function settingsForm(box, p) {
  const d = (await api(`/admin/plugins/${encodeURIComponent(p.id)}/settings`)).data;
  box.classList.remove("muted");
  box.innerHTML = `<form class="set-form">${Object.entries(d.schema).map(([k, spec]) => settingInput(k, spec, d.values[k])).join("")}
    <div class="row"><button type="submit" class="primary">Guardar</button>
      <button type="button" data-reset>Valores por defecto</button><span class="muted">Se aplican sin reiniciar.</span></div></form>`;
  const form = box.querySelector("form");
  const read = () => {
    const out = {};
    for (const [k, spec] of Object.entries(d.schema)) {
      const els = [...form.querySelectorAll(`[data-k="${k}"]`)];
      if (spec.type === "bool") out[k] = els[0].checked;
      else if (spec.type === "numbers") out[k] = els.map((e) => Number(e.value));
      else if (spec.type === "number" || spec.type === "integer") out[k] = els[0].value === "" ? null : Number(els[0].value);
      else out[k] = els[0].value;
    }
    return out;
  };
  const send = async (body) => {
    try {
      await api(`/admin/plugins/${encodeURIComponent(p.id)}/settings`, { method: "PUT", body: JSON.stringify(body) });
      saved();
      settingsForm(box, p);
    } catch (e) { fail(e); }
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); send(read()); });
  form.querySelector("[data-reset]").addEventListener("click", () => send(Object.fromEntries(Object.keys(d.schema).map((k) => [k, null]))));
}

const PLUGIN_TOPIC = { weather: "tiempo", hazards: "riesgos", space: "cielo", tracking: "trafico", city: "ciudad",
  energy: "energia", imagery: "tiempo", service: "tiempo" };

async function addons(el, app) {
  const [plugins, reg] = await Promise.all([api("/plugins").then((r) => r.data), loadWebPlugins()]);
  const topicOf = (p) => reg.widgets.find((w) => w.plugin === p.id)?.topic || PLUGIN_TOPIC[p.category] || "tiempo";
  const groups = {};
  for (const p of plugins) (groups[topicOf(p)] ||= []).push(p);
  const pending = plugins.some((p) => p.restart_pending);
  const coverageNote = (p) => {
    if (!p.coverage || p.coverage.scope === "global") return `<span class="muted">Cobertura mundial</span>`;
    const label = esc(p.coverage.label || "Cobertura regional");
    if (!app.locations.length) return `<span class="muted">${label}</span>`;
    const yes = app.locations.filter((l) => covers(p.coverage, l) === true).map((l) => l.name);
    return yes.length ? `<span class="muted">${label}</span> <span class="pill lvl-green">cubre ${esc(yes.join(", "))}</span>`
      : `<span class="muted">${label}</span> <span class="pill lvl-yellow">no cubre tus ubicaciones</span>`;
  };
  const row = (p) => {
    const [cls, label] = STATUS[p.status] || ["", p.status];
    return `<div class="addon" data-id="${esc(p.id)}" data-text="${esc(`${p.id} ${p.name} ${p.description}`.toLowerCase())}">
      <div class="addon-main"><div><b>${esc(p.name || p.id)}</b> <small class="muted">${esc(p.id)} ${esc(p.version || "")}</small>
        <span class="pill ${cls}">${label}</span>${p.restart_pending ? ` <span class="pill lvl-orange">reinicio pendiente</span>` : ""}</div>
        <div class="muted addon-desc">${esc(p.description || "")}</div>
        <div class="row">${coverageNote(p)}${p.missing_secrets?.length
          ? ` <a class="warn" href="#ajustes/fuentes">Falta: ${esc(p.missing_secrets.join(", "))}</a>` : ""}</div>
        ${p.has_settings && !IS_PAGES ? `<details class="addon-set"><summary>${icon("ajustes")} Ajustes</summary>
          <div class="set-box muted">Cargando…</div></details>` : ""}
      </div>
      <label class="switch" title="${IS_PAGES ? "Solo en una instalación personal" : p.disabled_by_env ? "Desactivado por DT_DISABLED_PLUGINS" : ""}"><input type="checkbox" data-enable
        ${p.enabled_desired ? "checked" : ""} ${p.disabled_by_env || IS_PAGES ? "disabled" : ""}><span>Activo</span></label></div>`;
  };
  el.innerHTML = `${IS_PAGES ? locked("Activar, desactivar y configurar addons") : ""}${pending ? `<div class="card banner warn" role="status" style="margin-bottom:16px"><b>Reinicio pendiente:</b>
      los addons activados o desactivados se aplican al reiniciar el servidor (el servicio, <code>dash-tiempo serve</code>
      o <code>python tasks.py dev</code>).</div>` : ""}
    <div class="row" style="margin-bottom:12px"><input id="addonFilter" placeholder="Buscar addon…" aria-label="Buscar addon" style="min-width:240px">
      <span class="muted">${plugins.filter((p) => p.status === "loaded").length} activos de ${plugins.length}</span></div>
    <div class="grid">${Object.entries(TOPICS).filter(([t]) => groups[t]).map(([t, name]) => `
      <div class="card span-6 addon-group" data-cat="${t}">${head(t, name, `<span class="muted">${groups[t].length}</span>`)}
        ${groups[t].map(row).join("")}</div>`).join("")}</div>`;
  el.querySelector("#addonFilter").addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    el.querySelectorAll(".addon").forEach((a) => { a.hidden = Boolean(q) && !a.dataset.text.includes(q); });
    el.querySelectorAll(".addon-group").forEach((g) => { g.hidden = ![...g.querySelectorAll(".addon")].some((a) => !a.hidden); });
  });
  if (IS_PAGES) return;
  el.querySelectorAll(".addon").forEach((r) => {
    const p = plugins.find((x) => x.id === r.dataset.id);
    r.querySelector("[data-enable]").addEventListener("change", async (e) => {
      try {
        await api(`/admin/plugins/${encodeURIComponent(p.id)}/enabled`, { method: "PUT", body: JSON.stringify({ enabled: e.target.checked }) });
        toast(`${p.name}: ${e.target.checked ? "se activará" : "se desactivará"} al reiniciar el servidor`, 5000);
        addons(el, app);
      } catch (err) { fail(err); e.target.checked = !e.target.checked; }
    });
    const det = r.querySelector(".addon-set");
    det?.addEventListener("toggle", () => det.open && settingsForm(det.querySelector(".set-box"), p), { once: true });
  });
}

// ---------------------------------------------------------------- Acceso y apps
const KEY_PRESETS = { "Solo lectura (apps y webs)": ["read:*"], "Lectura y tiempo real": ["read:*", "stream"],
  "Receptor propio (ingesta)": ["ingest:*"], "Administración completa": ["admin"] };

async function access(el) {
  if (IS_PAGES) { el.innerHTML = locked("El acceso (sesión y API keys)"); return; }
  const [status, keys] = await Promise.all([api("/auth/status").then((r) => r.data).catch(() => ({})),
                                            api("/admin/apikeys").then((r) => r.data).catch(() => null)]);
  el.innerHTML = `<div class="grid">
    <div class="card span-6">${head("lugar", "Sesión")}
      ${status.auth_enabled ? `<p>Has entrado como dueño de esta instancia.</p><p><a class="button" href="login.html?logout=1">Salir</a></p>`
        : `<p class="muted">Acceso sin contraseña: solo se admite desde este equipo (loopback).</p>`}
      <p class="attr">La contraseña se pone o se cambia con <code>dash-tiempo user set-password</code>. Para entrar desde fuera
        de casa, usa una VPN como Tailscale.</p></div>
    <div class="card span-6">${head("fuentes", "Nueva API key")}
      <form id="newKey" class="set-form">
        <div class="set-row"><label for="kName">Nombre</label><input id="kName" required maxlength="80" placeholder="p. ej. móvil o web estática"></div>
        <div class="set-row"><label for="kScope">Permisos</label><select id="kScope">${Object.keys(KEY_PRESETS).map((k) =>
          `<option>${esc(k)}</option>`).join("")}</select></div>
        <div><button class="primary">Crear key</button></div></form><div id="kNew"></div></div>
    <div class="card">${head("fuentes", "API keys", `<span class="muted">${keys ? keys.filter((k) => !k.revoked).length : "–"} activas</span>`)}
      ${keys === null ? `<div class="muted">Sin permiso para ver las keys.</div>` : keys.length ? `<div style="overflow-x:auto"><table><thead><tr>
        <th>Nombre</th><th>Permisos</th><th>Creada</th><th>Último uso</th><th></th></tr></thead><tbody>${keys.map((k) => `
        <tr class="${k.revoked ? "muted" : ""}"><td>${esc(k.name)}</td><td>${k.scopes.map((sc) => `<span class="pill">${esc(sc)}</span>`).join(" ")}</td>
        <td>${esc((k.created_at || "").slice(0, 10))}</td><td>${esc((k.last_used_at || "–").slice(0, 16).replace("T", " "))}</td>
        <td>${k.revoked ? "revocada" : `<button class="danger" data-revoke="${esc(k.id)}">Revocar</button>`}</td></tr>`).join("")}</tbody></table></div>`
        : `<div class="muted">Sin API keys. Crea una para tus apps o para la web estática.</div>`}</div>
  </div>`;
  el.querySelector("#newKey").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const d = (await api("/admin/apikeys", { method: "POST", body: JSON.stringify({
        name: el.querySelector("#kName").value.trim(), scopes: KEY_PRESETS[el.querySelector("#kScope").value] }) })).data;
      el.querySelector("#kNew").innerHTML = `<div class="card banner warn" style="margin-top:12px"><b>Copia el token ahora:</b>
        no se volverá a mostrar.<pre class="token">${esc(d.token)}</pre></div>`;
      el.querySelector("#kName").value = "";
    } catch (err) { fail(err); }
  });
  el.querySelectorAll("[data-revoke]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("¿Revocar esta key? Las apps que la usen dejarán de funcionar.")) return;
    try { await api(`/admin/apikeys/${b.dataset.revoke}`, { method: "DELETE" }); access(el); } catch (err) { fail(err); }
  }));
}

export const SETTINGS_TABS = [
  { id: "ubicaciones", label: "Ubicaciones", icon: "lugar", render: locations },
  { id: "paginas", label: "Páginas", icon: "panel", render: pages },
  { id: "addons", label: "Addons", icon: "temas", render: addons },
  { id: "apariencia", label: "Apariencia", icon: "auto", render: appearance },
  { id: "fuentes", label: "Fuentes y estado", icon: "fuentes", render: renderSources },
  { id: "acceso", label: "Acceso y apps", icon: "lugar", render: access },
];

const PAGES_NOTE = `<div class="card banner" role="note" style="margin-bottom:16px"><b>Edición web de solo lectura.</b>
  Lo que cambies aquí (tus lugares, el orden de las tarjetas, la apariencia) se guarda solo en este navegador y no
  afecta a nadie más. Los apartados bloqueados (addons, acceso) son solo para una instalación personal de Otea.</div>`;

export async function renderSettings(view, app, sub) {
  await renderTabs(view, app, "ajustes", SETTINGS_TABS, sub,
    IS_PAGES ? PAGES_NOTE : "");
}

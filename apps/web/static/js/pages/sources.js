import { api, esc, fmtTime, toast } from "../api.js";
import { loadWebPlugins } from "../plugins.js";

export async function renderSources(view) {
  const [plugins, sources, ready, web] = await Promise.all([api("/plugins"), api("/sources"), api("/ready"),
                                                           loadWebPlugins()]);
  const webErr = Object.fromEntries(web.errors.map((e) => [e.id, `${e.stage}: ${e.error}`]));
  const conn = ready.data.checks.connectivity || {};
  const s = sources.data;
  const mb = (s.store.bytes / 1048576).toFixed(1);
  view.innerHTML = `
  <div class="grid">
    <div class="card span-4"><h2>Almacén</h2><dl class="kv">
      <dt>Motor</dt><dd>${esc(ready.data.checks.store.backend)} ${esc(ready.data.checks.store.version || "")}</dd>
      <dt>Tamaño</dt><dd>${mb} MB</dd>
      ${Object.entries(s.store).filter(([k]) => k !== "bytes").map(([k, v]) => `<dt>${esc(k)}</dt><dd>${Number(v).toLocaleString("es-ES")}</dd>`).join("")}
      <dt>Planificador</dt><dd>${esc(ready.data.checks.scheduler)}</dd>
      <dt>Conexión</dt><dd class="${conn.state === "online" ? "ok" : "err"}">${esc(conn.state || "–")}${conn.enabled ? "" : " (sin sondas)"}</dd></dl></div>
    <div class="card span-8"><h2>Plugins</h2><div class="scroll"><table><thead><tr><th>Plugin</th><th>Estado</th><th>Categoría</th>
      <th>Tareas</th><th>Capas</th><th>Web</th></tr></thead><tbody>${plugins.data.map((p) => `<tr>
        <td><b>${esc(p.name || p.id)}</b><br><small>${esc(p.description || "")}</small></td>
        <td class="${esc(p.status)}">${esc(p.status)}${p.missing_secrets?.length ? `<br><small>falta: ${p.missing_secrets.map(esc).join(", ")}</small>` : ""}
          ${p.error ? `<br><small>${esc(p.error)}</small>` : ""}
          ${p.install_hint ? `<br><small>instala: <code>${esc(p.install_hint)}</code></small>` : ""}</td>
        <td>${esc(p.category || "")}</td><td>${(p.tasks || []).length}</td><td>${(p.layers || []).length}</td>
        <td>${webErr[p.id] ? `<small class="err">${esc(webErr[p.id])}</small>` : p.web_entry ? "✓" : ""}</td></tr>`).join("")}
      </tbody></table></div></div>
    <div class="card" id="directory"><h2>Directorio de capacidades <span class="right muted">qué existe, qué está activo y qué falta</span></h2>
      <label class="muted">Mostrar <select data-dir-filter><option value="all">todas</option><option value="issues">solo las que necesitan algo</option></select></label>
      <div class="scroll"><table><thead><tr><th>Capacidad</th><th>Implementada</th><th>Habilitada</th><th>Cobertura</th><th>Último éxito</th>
        <th>Requisitos</th><th>En Pages</th></tr></thead><tbody data-dir-body></tbody></table></div>
      <div class="attr">«En Pages» depende de la lista de exclusión del exportador (<code>infrastructure/pages/pages.yaml</code>), que el servidor aún no publica: se muestra «–» hasta entonces.</div></div>
    <div class="card" id="keysCard"><h2>API keys y caducidades <span class="right muted">avisa 14 días antes</span></h2>
      <div class="muted">Cargando…</div></div>
    <div class="card"><h2>Fuentes <span class="right muted">última ejecución de cada producto</span></h2><div class="scroll"><table>
      <thead><tr><th>Fuente</th><th>Producto</th><th>Estado</th><th>Ejecuciones (ok)</th><th>Registros nuevos</th><th>Última</th><th>Error</th></tr></thead>
      <tbody>${s.summary.map((r) => `<tr><td>${esc(r.source)}</td><td>${esc(r.product)}</td><td class="${esc(r.last_status)}">${esc(r.last_status)}</td>
        <td>${r.runs} (${r.ok})</td><td>${Number(r.accepted || 0).toLocaleString("es-ES")}</td><td>${fmtTime(r.last_run)}</td>
        <td><small class="err">${esc(r.last_error || "")}</small></td></tr>`).join("")}</tbody></table></div></div>
    <div class="card"><h2>Tareas programadas <span class="right muted">cron en UTC</span></h2><div class="scroll"><table>
      <thead><tr><th>Tarea</th><th>Programación</th><th>Última ejecución</th><th></th></tr></thead>
      <tbody>${s.tasks.map((t) => `<tr><td>${esc(t.name)}</td><td><code>${esc(t.schedule || "manual")}</code></td>
        <td class="${t.last ? (t.last.ok ? "ok" : "err") : ""}">${t.last ? `${fmtTime(t.last.at)} ${t.last.ok ? "✓" : "✗ " + esc(t.last.error || "")}` : "–"}</td>
        <td><button data-run="${esc(t.name)}">Ejecutar ahora</button></td></tr>`).join("")}</tbody></table></div></div>
  </div>`;
  renderDirectory(view, plugins.data, s.summary);
  renderKeys(view.querySelector("#keysCard")).catch((e) => {
    view.querySelector("#keysCard").innerHTML += `<div class="err">${esc(e.message)}</div>`; });
  view.querySelectorAll("[data-run]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const r = await api(`/admin/tasks/${encodeURIComponent(b.dataset.run)}/run`, { method: "POST" });
      toast(r.data.started ? `Lanzada ${b.dataset.run}` : `${b.dataset.run} ya estaba en marcha`);
    } catch (e) { toast(e.message); }
  }));
}

const norm = (x) => String(x || "").toLowerCase().replace(/[^a-z0-9]/g, "");
const PLUGIN_STATUS = { loaded: ["activa", "ok"], disabled: ["desactivada", "muted"], needs_key: ["necesita key", "warn"], needs_device: ["necesita un dispositivo", "warn"],
  needs_dependency: ["falta una dependencia", "warn"], error: ["con error", "err"] };

// Directorio: cruza el manifiesto de cada plugin con el último éxito de sus fuentes
function renderDirectory(view, plugins, summary) {
  const lastOk = {};
  for (const r of summary) {
    if (!r.last_success_at) continue;
    const k = norm(r.source);
    if (!lastOk[k] || r.last_success_at > lastOk[k]) lastOk[k] = r.last_success_at;
  }
  const rows = plugins.map((p) => {
    const issues = [];
    if (p.missing_secrets?.length) issues.push(`sin key: ${p.missing_secrets.join(", ")}`);
    if (p.missing_packages?.length) issues.push(`sin dependencia: ${p.missing_packages.join(", ")}`);
    if (p.error) issues.push("con error");
    if (p.restart_pending) issues.push("reinicio pendiente");
    const [label, cls] = p.status === "loaded" && !p.enabled_desired ? ["se desactivará al reiniciar", "warn"]
      : PLUGIN_STATUS[p.status] || [p.status, ""];
    const ok = lastOk[norm(p.id)] || Object.entries(lastOk).find(([k]) => k.startsWith(norm(p.id)))?.[1];
    return { p, issues, label, cls, ok, bad: issues.length > 0 || p.status !== "loaded" };
  });
  const body = view.querySelector("[data-dir-body]");
  const draw = () => {
    const only = view.querySelector("[data-dir-filter]").value === "issues";
    body.innerHTML = rows.filter((r) => !only || r.bad).map(({ p, issues, label, cls, ok }) => `<tr>
      <td><b>${esc(p.name || p.id)}</b><br><small class="muted">${esc(p.category || "")}</small></td>
      <td>v${esc(p.version || "?")}</td>
      <td class="${cls}">${esc(label)}</td>
      <td>${esc(p.coverage?.label || (p.coverage?.scope === "global" ? "Global" : "–"))}</td>
      <td>${ok ? esc(fmtTime(ok)) : p.tasks?.length ? '<span class="muted">sin ejecuciones correctas</span>' : '<span class="muted">sin tareas</span>'}</td>
      <td>${issues.length ? issues.map((i) => `<span class="warn">${esc(i)}</span>`).join("<br>") : '<span class="muted">ninguno</span>'}</td>
      <td class="muted">–</td></tr>`).join("") || `<tr><td colspan="7" class="muted">Nada que mostrar.</td></tr>`;
  };
  view.querySelector("[data-dir-filter]").addEventListener("change", draw);
  draw();
}

const KEY_STATUS = { missing: ["falta", "warn"], unknown: ["sin fecha", "muted"], ok: ["al día", "ok"],
  warn: ["caduca pronto", "warn"], urgent: ["caduca ya", "err"], expired: ["caducada", "err"] };
const KEY_SOURCE = { jwt: "leída de la key", manual: "fijada a mano", estimated: "estimada desde que la guardaste" };

// Keys de los plugins: estado, caducidad y dónde renovarlas. La fecha a mano sirve para las que no la traen.
async function renderKeys(card) {
  const keys = (await api("/keys")).data;
  const body = keys.length ? `<div class="scroll"><table><thead><tr><th>Key</th><th>Estado</th><th>Caduca</th>
    <th>Fecha a mano</th><th>Renovar</th></tr></thead><tbody>${keys.map((k) => {
      const [label, cls] = KEY_STATUS[k.status] || [k.status, ""];
      return `<tr><td><b>${esc(k.label || k.name)}</b><br><small class="muted">secrets/${esc(k.name)} · ${esc(k.plugins.join(", "))}</small></td>
        <td class="${cls}">${esc(label)}</td>
        <td>${k.expires_at ? `${esc(fmtTime(k.expires_at, undefined, { day: "numeric", month: "short", year: "numeric" }))}
          <br><small class="muted">${Math.round(k.days_left)} días · ${esc(KEY_SOURCE[k.expiry_source] || "")}</small>` : "–"}</td>
        <td>${k.present ? `<input type="date" data-key="${esc(k.name)}" aria-label="Caducidad de ${esc(k.label || k.name)}"
          value="${k.expiry_source === "manual" ? esc(k.expires_at.slice(0, 10)) : ""}">
          ${k.expiry_source === "manual" ? `<button data-auto="${esc(k.name)}">Automática</button>` : ""}` : "–"}</td>
        <td>${k.renew_url ? `<a href="${esc(k.renew_url)}" target="_blank" rel="noopener">Pedir key</a>` : ""}
          ${k.notes ? `<br><small class="muted">${esc(k.notes)}</small>` : ""}</td></tr>`;
    }).join("")}</tbody></table></div>`
    : `<div class="empty">Ningún plugin activo pide keys.</div>`;
  card.innerHTML = `<h2>API keys y caducidades <span class="right muted">avisa 14 días antes</span></h2>${body}
    <div class="attr">La key nueva se guarda en la carpeta de secretos con el nombre de la tabla; no hace falta reiniciar.
      Nunca se muestra ni se envía por la API.</div>`;
  const save = async (name, date) => {
    try {
      await api(`/admin/keys/${encodeURIComponent(name)}/expiry`, { method: "PUT", body: JSON.stringify({ expires_at: date }) });
      toast(date ? `Caducidad de ${name}: ${date}` : `${name}: caducidad automática`);
      renderKeys(card);
    } catch (e) { toast(e.message); }
  };
  card.querySelectorAll("[data-key]").forEach((el) => el.addEventListener("change", () => save(el.dataset.key, el.value || null)));
  card.querySelectorAll("[data-auto]").forEach((el) => el.addEventListener("click", () => save(el.dataset.auto, null)));
}

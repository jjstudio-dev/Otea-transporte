// Edición temática de Pages (Tiempo, Transporte, Alertas o Global). Lee el bloque `edition` de static.json
// (lo escribe tools/export_static.py desde infrastructure/pages/pages.yaml) y, sin tocar el diseño:
//  · cambia los textos de cabecera y oculta lo que esa edición no ingiere;
//  · añade la «Familia Otea»: enlaces a las otras ediciones y al proyecto completo para servidor propio.
//  · deja en el menú (barra lateral y cabecera de las vistas) solo las secciones de esa edición, en su orden y con su nombre.
// Sin bloque `edition` no hace nada. Script clásico: el exportador lo pone tras pages/boot.js en cada página.
(function () {
  const boot = document.querySelector("script[data-base]");
  const base = boot ? boot.dataset.base : "/";
  // Otros scripts (el mapa) esperan a esto para saber en qué edición están
  window.oteaEdition = fetch(base + "static.json").then((r) => r.json()).then((s) => s.edition || null).catch(() => null);

  // Todas las secciones que existen (clave → destino dentro de v2/). Cada edición elige y ordena las suyas en `nav`.
  const SECTIONS = {
    panel: { to: "#panel", label: "Vista general" }, meteorologia: { to: "#meteorologia", label: "Meteorología" },
    lugar: { to: "#lugar", label: "Lugar" }, riesgos: { to: "#riesgos", label: "Riesgos" },
    alertas: { to: "alertas.html", label: "Alertas" }, transporte: { to: "transporte.html", label: "Transporte" },
    tema: { to: "#tema", label: "Entorno y temas" }, clima: { to: "#clima", label: "Clima e históricos" },
    mapa: { to: "mapa.html", label: "Mapa" }, preparacion: { to: "#preparacion", label: "Mi preparación" },
    emergencia: { to: "emergencia.html", label: "Emergencia" }, ajustes: { to: "#ajustes", label: "Ajustes y fuentes" },
  };
  const NAV = {
    global: ["panel", "meteorologia", "lugar", "riesgos", "alertas", "transporte", "tema", "clima", "mapa", "preparacion", "emergencia", "ajustes"],
    tiempo: ["panel", "meteorologia", "lugar", "riesgos", "clima", "mapa", "preparacion", "ajustes"],
    alertas: ["alertas", { key: "riesgos", label: "Avisos por zona" }, { key: "mapa", label: "Mapa de riesgos" }, "lugar", "emergencia", "preparacion", "ajustes"],
    transporte: [{ key: "transporte", label: "Trenes en vivo" }, { key: "mapa", label: "Mapa y capas" }, { key: "alertas", label: "Alertas de la red" }, "ajustes"],
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ready = (fn) => (document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", fn, { once: true }) : fn());

  const CSS = `
  .ed-home{display:inline-flex;align-items:center;gap:6px;padding:6px 12px;margin:6px 8px;border-radius:999px;border:1px solid rgba(127,127,127,.35);
    color:inherit;text-decoration:none;font-size:13px;font-weight:600;white-space:nowrap;background:rgba(127,127,127,.12)}
  .ed-home:hover{background:rgba(95,208,165,.22)}
  .ed-home.float{position:fixed;z-index:60;left:10px;bottom:10px;margin:0;background:rgba(20,35,32,.9);color:#e8f1ee}
  .fam-label{margin:18px 14px 6px;font-size:11px;letter-spacing:.12em;opacity:.6}
  .fam-nav{display:grid;gap:2px;padding:0 8px}
  .fam-nav a,.fam-links a{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:10px;color:inherit;text-decoration:none;font-size:14px}
  .fam-nav a:hover,.fam-links a:hover{background:rgba(127,127,127,.16)}
  .fam-nav a[aria-current],.fam-links a[aria-current]{background:rgba(95,208,165,.16);font-weight:600}
  .fam-nav a small{opacity:.6;margin-left:auto}
  .fam-chip{position:fixed;left:50%;bottom:10px;transform:translateX(-50%);z-index:9000;font:13px system-ui,sans-serif;
    color:#e8f1ee;background:rgba(20,35,32,.94);border:1px solid rgba(255,255,255,.16);border-radius:14px;max-width:92vw}
  .fam-chip summary{cursor:pointer;padding:7px 14px;list-style:none;white-space:nowrap}
  .fam-chip summary::-webkit-details-marker{display:none}
  .fam-chip .fam-links{display:grid;padding:4px 6px 8px}
  .fam-chip .fam-links a{color:#e8f1ee}
  .fam-section{margin:40px 0}
  .fam-section h2{margin:0 0 6px}
  .fam-section>p{margin:0 0 16px;opacity:.75}
  .fam-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
  .fam-card{display:flex;flex-direction:column;gap:6px;padding:16px;border-radius:16px;color:inherit;text-decoration:none;
    background:rgba(127,127,127,.10);border:1px solid rgba(127,127,127,.28)}
  .fam-card:hover{border-color:currentColor}
  .fam-card b{font-size:16px}.fam-card span{font-size:14px;opacity:.8}
  .fam-card.here{border-color:#5fd0a5;background:rgba(95,208,165,.12)}
  .fam-card.parent{grid-column:1/-1}
  .fam-tag{font-size:11px;letter-spacing:.1em;opacity:.65}
  .covers{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 0;padding:0;list-style:none}
  .covers li{padding:4px 12px;border-radius:999px;font-size:13px;background:rgba(95,208,165,.16)}
  .ed-local{font-size:13px;opacity:.7;margin:12px 0 16px}
  .fam-menu{position:relative;font:13px system-ui,sans-serif;margin-left:auto;flex:none}
  .top-actions .fam-menu{margin:0 6px 0 0}
  .fam-menu summary{cursor:pointer;list-style:none;padding:7px 14px;border-radius:999px;border:1px solid rgba(127,127,127,.35);white-space:nowrap}
  .fam-menu summary::-webkit-details-marker{display:none}
  .fam-menu summary::after{content:" \\25BE";opacity:.6}
  .fam-menu[open] summary{background:rgba(95,208,165,.16);border-color:#5fd0a5}
  .fam-pop{position:absolute;right:0;top:calc(100% + 8px);z-index:9500;min-width:230px;padding:8px;border-radius:14px;
    background:rgba(20,35,32,.97);color:#e8f1ee;border:1px solid rgba(255,255,255,.16);box-shadow:0 12px 40px #0006;display:grid;gap:2px}
  .fam-pop a{display:flex;gap:8px;padding:9px 12px;border-radius:10px;color:inherit;text-decoration:none}
  .fam-pop a:hover{background:rgba(255,255,255,.09)}.fam-pop a[aria-current]{background:rgba(95,208,165,.2);font-weight:600}
  .fam-pop a small{margin-left:auto;opacity:.6}.fam-pop-title{margin:4px 12px 6px;font-size:11px;letter-spacing:.12em;opacity:.55}
  .ed-bar{position:fixed;z-index:9100;top:8px;left:50%;transform:translateX(-50%);display:flex;gap:2px;align-items:center;max-width:94vw;overflow-x:auto;
    padding:4px 6px;border-radius:999px;font:13px system-ui,sans-serif;color:#e8f1ee;background:rgba(20,35,32,.94);border:1px solid rgba(255,255,255,.16)}
  .ed-bar a{padding:6px 12px;border-radius:999px;color:inherit;text-decoration:none;white-space:nowrap}
  .ed-bar a:hover{background:rgba(255,255,255,.1)}.ed-bar a[aria-current]{background:rgba(95,208,165,.22);font-weight:600}
  [data-theme=light] .fam-pop{background:rgba(247,250,242,.98);color:#263b31;border-color:rgba(51,77,47,.2)}`;

  function links(ed, withSummary) {
    const all = [{ ...ed.self, here: true }, ...ed.siblings.map((s) => ({ ...s })), ...(ed.parent ? [{ ...ed.parent, parent: true }] : [])];
    return all.map((s) => `<a href="${esc(s.url)}"${s.here ? ' aria-current="page"' : ""} ${s.here ? "" : 'rel="noopener"'}>
      <span>${esc(s.name)}</span>${withSummary ? "" : s.parent ? "<small>completo</small>" : ""}</a>`).join("");
  }

  // ---- menú de la edición
  const norm = (k) => (typeof k === "string" ? { key: k } : k);
  /** Qué sección es un enlace del menú: por su fichero (mapa.html) o, en la vista general, por su ancla (#lugar). */
  function keyOf(href) {
    let u;
    try { u = new URL(href, location.href); } catch { return null; }
    const file = u.pathname.split("/").pop();
    for (const [key, s] of Object.entries(SECTIONS)) {
      if (s.to.startsWith("#") ? !file.endsWith(".html") || file === "index.html" ? u.hash === s.to : false : file === s.to) return key;
    }
    return null;
  }
  function applyNav(ed) {
    const spec = (ed.nav || NAV[ed.id] || NAV.global).map(norm);
    const order = new Map(spec.map((s, i) => [s.key, i]));
    const label = (key) => spec.find((s) => s.key === key)?.label || SECTIONS[key].label;
    // Barra lateral del panel: se reordenan y se ocultan los elementos que ya están (conservan sus enlaces y contadores)
    const side = document.querySelector('.sidebar nav[aria-label="Principal"]');
    if (side) {
      for (const a of side.querySelectorAll("a.nav-item")) {
        const key = keyOf(a.getAttribute("href"));
        const on = order.has(key);
        a.hidden = !on;
        a.style.display = on ? "" : "none";
        if (on) { a.style.order = order.get(key); a.querySelector("span")?.replaceChildren(label(key)); }
      }
      side.style.display = "flex";
      side.style.flexDirection = "column";
    }
    // Cabecera de las vistas a pantalla completa (mapa, emergencia…): se reconstruye con el mismo menú
    const file = location.pathname.split("/").pop();
    document.querySelectorAll(".suite-header nav").forEach((nav) => {
      nav.innerHTML = spec.filter((s) => SECTIONS[s.key]).map((s) => {
        const def = SECTIONS[s.key];
        const cur = !def.to.startsWith("#") && file === def.to;
        return `<a href="${esc(base + "v2/" + def.to)}"${cur ? ' aria-current="page"' : ""}>${esc(s.label || def.label)}</a>`;
      }).join("");
    });
  }

  /** Páginas sin cabecera ni barra lateral de la suite (vista clásica): una barra flotante con el mismo menú, para no quedar atrapado. */
  function floatingNav(ed) {
    if (document.querySelector(".suite-header, .sidebar nav")) return;
    const spec = (ed.nav || NAV[ed.id] || NAV.global).map(norm).filter((s) => SECTIONS[s.key]);
    document.body.insertAdjacentHTML("beforeend", `<nav class="ed-bar" aria-label="Secciones de ${esc(ed.name)}">${
      spec.map((s) => `<a href="${esc(base + "v2/" + SECTIONS[s.key].to)}">${esc(s.label || SECTIONS[s.key].label)}</a>`).join("")}</nav>`);
  }

  // ---- volver a la portada de la edición desde cualquier vista (el panel, el mapa, Transporte…)
  function homeButton(ed) {
    const html = `<a class="ed-home" href="${esc(base)}" title="Portada de ${esc(ed.name)}">← Inicio</a>`;
    const anchor = document.querySelector(".brand, .suite-brand, .tp-brand");
    if (anchor) anchor.insertAdjacentHTML("beforebegin", html);
    else document.body.insertAdjacentHTML("beforeend", html.replace('class="ed-home"', 'class="ed-home float"'));
  }

  // ---- selector de ediciones: un botón compacto en la cabecera (no un bloque dentro del menú)
  function familyMenu(ed) {
    const html = `<details class="fam-menu"><summary><span>Otea · ${esc(ed.name)}</span></summary>
      <div class="fam-pop" role="menu"><p class="fam-pop-title">EDICIONES DE OTEA</p>${links(ed)}</div></details>`;
    const host = document.querySelector(".top-actions") || document.querySelector(".suite-header")
      || document.querySelector(".tp-bar") || document.querySelector(".al-bar");
    if (host) { host.insertAdjacentHTML(host.matches(".top-actions") ? "afterbegin" : "beforeend", html); return; }
    document.body.insertAdjacentHTML("beforeend",
      `<details class="fam-chip"><summary>Otea · ${esc(ed.name)} ▴</summary><div class="fam-links">${links(ed)}</div></details>`);
  }

  function texts(ed, home) {
    const set = (sel, html) => { const el = document.querySelector(sel); if (el && html) el.innerHTML = html; };
    if (ed.title) document.title = home ? `${ed.title} — Tu observatorio del entorno` : document.title.replace(/^Otea/, ed.title);
    if (home) {
      if (ed.description) document.querySelector('meta[name="description"]')?.setAttribute("content", ed.description);
      set(".hero .eyebrow", esc(ed.eyebrow));
      set(".hero h1", esc(ed.headline));
      set(".hero .lead", esc(ed.lead));
      const brand = document.querySelector(".brand");
      if (brand && ed.name) brand.insertAdjacentHTML("beforeend", `<span class="ed-name" style="font-size:.7em;opacity:.7;margin-left:8px">${esc(ed.name)}</span>`);
      if (ed.covers?.length) document.querySelector(".hero .lead")?.insertAdjacentHTML("afterend",
        `<ul class="covers">${ed.covers.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`);
      if (ed.local_only?.length) document.querySelector(".hero .actions")?.insertAdjacentHTML("beforebegin",
        `<p class="ed-local">Solo en la instalación completa: ${ed.local_only.map(esc).join(" · ")}.</p>`);
    }
    // En Pages no hay servidor propio: lo personal vive en el navegador del visitante
    set(".local-card p", "Tus lugares se guardan solo en este navegador.");
    const v2 = ed.v2 || {};
    // workspace.js reescribe el título al cambiar de sección; solo se sustituye el de la vista general
    const heading = document.querySelector(".page-heading");
    if (heading && (v2.title || v2.subtitle)) {
      const retitle = () => {
        const h1 = heading.querySelector("h1");
        if (!h1 || !h1.textContent.startsWith("Un paso por delante")) return;
        obs.disconnect();
        set(".page-heading h1", esc(v2.title) && `${esc(v2.title)}<span>.</span>`);
        set(".page-heading .subtitle", esc(v2.subtitle));
        obs.observe(heading, { childList: true, subtree: true, characterData: true });
      };
      const obs = new MutationObserver(retitle);
      retitle();
    }
    const cap = document.querySelector(".brand-caption");
    if (cap && ed.name) cap.textContent = `TU OBSERVATORIO DEL ENTORNO · ${ed.name.toUpperCase()}`;
    if (v2.hide?.length) {
      const st = document.createElement("style");
      st.textContent = v2.hide.map((s) => `${s}{display:none!important}`).join("\n");
      document.head.appendChild(st);
    }
  }

  function family(ed, home) {
    if (home) {
      const parent = ed.parent && `<a class="fam-card parent" href="${esc(ed.parent.url)}" rel="noopener"><span class="fam-tag">PROYECTO COMPLETO</span>
        <b>${esc(ed.parent.name)}</b><span>${esc(ed.parent.summary)}</span></a>`;
      const cards = [{ ...ed.self, here: true }, ...ed.siblings].map((s) =>
        `<a class="fam-card${s.here ? " here" : ""}" href="${esc(s.url)}"${s.here ? ' aria-current="page"' : ' rel="noopener"'}>
          <span class="fam-tag">${s.here ? "ESTÁS AQUÍ" : "OTRA EDICIÓN"}</span><b>${esc(s.name)}</b><span>${esc(s.summary)}</span></a>`).join("");
      const sec = `<section class="fam-section" id="familia" aria-labelledby="famTitle"><h2 id="famTitle">Familia Otea</h2>
        <p>Cada edición se centra en un tema, para que encuentres lo que buscas sin ruido y la historia de datos dure más.</p>
        <div class="fam-grid">${cards}${parent || ""}</div></section>`;
      // Enlaces de la cabecera: solo las vistas que esta edición tiene
      const keep = new Set((ed.nav || NAV[ed.id] || NAV.global).map((k) => norm(k).key));
      const link = { "v2/": "panel", "v2/alertas.html": "alertas", "v2/transporte.html": "transporte", "v2/mapa.html": "mapa" };
      document.querySelectorAll(".top-links a").forEach((a) => { const k = link[a.getAttribute("href")]; if (k && !keep.has(k)) a.hidden = true; });
      document.querySelector("#datos")?.insertAdjacentHTML("beforebegin", sec);
      document.querySelector(".top-links")?.insertAdjacentHTML("beforeend", '<a href="#familia">Familia Otea</a>');
      return;
    }
    familyMenu(ed);
  }

  window.oteaEdition.then((ed) => {
    if (!ed) return;
    ready(() => {
      const home = !!document.querySelector(".hero") && !!document.querySelector("#communities");
      document.documentElement.dataset.tema = ed.id;
      const st = document.createElement("style");
      st.textContent = CSS;
      document.head.appendChild(st);
      texts(ed, home);
      // En Transporte la portada es el propio visor: no hay a dónde volver
      if (!home) { applyNav(ed); if (ed.id !== "transporte") homeButton(ed); floatingNav(ed); }
      family(ed, home);
    });
  });
})();

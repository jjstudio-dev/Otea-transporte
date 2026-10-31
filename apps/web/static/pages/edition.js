// Edición temática de Pages (Tiempo, Transporte, Alertas o Global). Lee el bloque `edition` de static.json
// (lo escribe tools/export_static.py desde infrastructure/pages/pages.yaml) y, sin tocar el diseño:
//  · cambia los textos de cabecera y oculta lo que esa edición no ingiere;
//  · añade la «Familia Otea»: enlaces a las otras ediciones y al proyecto completo para servidor propio.
// Sin bloque `edition` no hace nada. Script clásico: el exportador lo pone tras pages/boot.js en cada página.
(function () {
  const boot = document.querySelector("script[data-base]");
  const base = boot ? boot.dataset.base : "/";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ready = (fn) => (document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", fn, { once: true }) : fn());

  const CSS = `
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
  .ed-local{font-size:13px;opacity:.7;margin:10px 0 0}`;

  function links(ed, withSummary) {
    const all = [{ ...ed.self, here: true }, ...ed.siblings.map((s) => ({ ...s })), ...(ed.parent ? [{ ...ed.parent, parent: true }] : [])];
    return all.map((s) => `<a href="${esc(s.url)}"${s.here ? ' aria-current="page"' : ""} ${s.here ? "" : 'rel="noopener"'}>
      <span>${esc(s.name)}</span>${withSummary ? "" : s.parent ? "<small>completo</small>" : ""}</a>`).join("");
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
      document.querySelector("#datos")?.insertAdjacentHTML("beforebegin", sec);
      document.querySelector(".top-links")?.insertAdjacentHTML("beforeend", '<a href="#familia">Familia Otea</a>');
      return;
    }
    const side = document.querySelector(".sidebar-bottom");
    if (side) {
      side.insertAdjacentHTML("beforebegin", `<div class="fam-label">FAMILIA OTEA</div><nav class="fam-nav" aria-label="Familia Otea">${links(ed)}</nav>`);
      return;
    }
    document.body.insertAdjacentHTML("beforeend",
      `<details class="fam-chip"><summary>Otea · ${esc(ed.name)} ▴</summary><div class="fam-links">${links(ed)}</div></details>`);
  }

  fetch(base + "static.json").then((r) => r.json()).then((site) => {
    const ed = site.edition;
    if (!ed) return;
    ready(() => {
      const home = !!document.querySelector(".hero") && !!document.querySelector("#communities");
      document.documentElement.dataset.tema = ed.id;
      const st = document.createElement("style");
      st.textContent = CSS;
      document.head.appendChild(st);
      texts(ed, home);
      family(ed, home);
    });
  }).catch(() => { /* sin static.json (servidor propio): nada que hacer */ });
})();

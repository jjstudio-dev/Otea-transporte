// Arranque de la edición Pages (tools/export_static.py lo pone el primero en cada página).
// La web llama a /v1 como si hubiera servidor: el service worker de Pages (pages/sw-core.js) responde con los
// datos exportados. Hasta que controla la página, los módulos esperan (el exportador los deja como
// type="text/x-otea-module") para que nada arranque contra un /v1 que no existe.
(function () {
  const script = document.currentScript;
  const base = script.dataset.base || "/";
  // La web lo lee (Ajustes) para saber que es la edición de solo lectura y no ofrecer lo que necesita servidor
  document.documentElement.dataset.edition = "pages";

  function start() {
    document.querySelectorAll('script[type="text/x-otea-module"]').forEach((old) => {
      const s = document.createElement("script");
      for (const a of old.attributes) if (a.name !== "type") s.setAttribute(a.name, a.value);
      s.type = "module";
      s.textContent = old.textContent;
      old.replaceWith(s);
    });
  }
  function whenReady(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn, { once: true });
    else fn();
  }
  function fail(msg) {
    whenReady(() => {
      const box = document.createElement("div");
      box.setAttribute("role", "alert");
      box.style.cssText = "position:fixed;inset:auto 16px 16px;padding:12px 16px;border-radius:12px;"
        + "background:#7a1f1f;color:#fff;font:14px system-ui;z-index:99999";
      box.textContent = msg;
      document.body.appendChild(box);
    });
  }

  // El lugar elegido (V1: dt.location, V2: otea.v2.location) se le dice al service worker: así /digest y /nearby
  // sin lugar responden con el de ese lugar y no con las 54 ciudades a la vez
  const LOC_KEYS = ["otea.v2.location", "dt.location"];
  function tell(id) {
    if (id && navigator.serviceWorker && navigator.serviceWorker.controller) {
      navigator.serviceWorker.controller.postMessage({ type: "otea:selected", id });
    }
  }
  function selected() {
    for (const k of LOC_KEYS) {
      try { const v = JSON.parse(localStorage.getItem(k)); if (v) return v; } catch { /* sin almacenamiento */ }
    }
    return null;
  }
  try {
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = function (k, v) {
      setItem.call(this, k, v);
      if (this === localStorage && LOC_KEYS.includes(k)) { try { tell(JSON.parse(v)); } catch { /* no es JSON */ } }
    };
  } catch { /* navegador sin Storage */ }

  if (!("serviceWorker" in navigator)) {
    fail("Este navegador no admite service workers: la edición web de Otea los necesita para leer sus datos.");
    return;
  }
  if (navigator.serviceWorker.controller) { tell(selected()); whenReady(start); return; }
  navigator.serviceWorker.addEventListener("controllerchange", () => { tell(selected()); whenReady(start); }, { once: true });
  navigator.serviceWorker.register(base + "sw.js", { scope: base })
    .then(() => navigator.serviceWorker.ready)
    .then(() => {
      // Recarga forzada (Mayús+F5): la página no queda controlada hasta la siguiente carga normal
      setTimeout(() => { if (!navigator.serviceWorker.controller) location.reload(); }, 1500);
    })
    .catch((e) => fail("No se pudo activar el modo sin servidor: " + e.message));
})();

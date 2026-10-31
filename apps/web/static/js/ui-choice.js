// Interfaz elegida: la V2 (v2/) es la principal y la V1 queda como «clásica». Script clásico en <head> (sin
// módulos, para decidir antes de pintar). Lo cargan la V1 (index.html) y la V2 (v2/index.html).
// - En la raíz del servidor, la V1 solo se queda si se eligió la clásica (otea.ui = "clasica" o ?ui=clasica);
//   si no, salta a v2/ con el mismo #hash.
// - Los enlaces [data-ui-switch="v2" | "clasica"] guardan la elección y llevan a la otra interfaz.
// - En la edición Pages (pages/boot.js, script[data-base]) la V1 vive en clasica/ y no hay salto automático.
(function () {
  const KEY = "otea.ui";
  const script = document.currentScript;
  const root = new URL("../", script.src);          // js/ui-choice.js → raíz del sitio (también bajo la base de Pages)
  const pages = !!document.querySelector("script[data-base]");
  const target = { v2: new URL("v2/", root).href, clasica: new URL(pages ? "clasica/" : "./?ui=clasica", root).href };

  function read() { try { return localStorage.getItem(KEY); } catch { return null; } }
  function save(ui) { try { localStorage.setItem(KEY, ui); } catch { /* sin almacenamiento: vale el ?ui= */ } }

  const param = new URLSearchParams(location.search).get("ui");
  if (param === "clasica" || param === "v2") save(param);

  if (script.hasAttribute("data-ui-redirect") && !pages) {
    if (param !== "clasica" && read() !== "clasica") {
      location.replace(target.v2 + location.hash);
      return;
    }
    if (param) {                                     // URL limpia: la elección ya está guardada
      const url = new URL(location.href);
      url.searchParams.delete("ui");
      history.replaceState(history.state, "", url);
    }
  }

  document.addEventListener("click", (e) => {
    const link = e.target.closest && e.target.closest("[data-ui-switch]");
    if (link) save(link.dataset.uiSwitch);
  });
  function wire() {
    document.querySelectorAll("[data-ui-switch]").forEach((a) => {
      const ui = a.dataset.uiSwitch;
      if (target[ui]) a.href = ui === "v2" ? target.v2 + location.hash : target[ui];
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire, { once: true });
  else wire();
  addEventListener("hashchange", wire);
})();

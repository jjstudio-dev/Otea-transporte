// Tema claro/oscuro por dispositivo. Script clásico (no módulo) que se carga en <head> antes de pintar, para
// que no parpadee; la CSP no permite scripts en línea. "auto" sigue al sistema (light-dark() en app.css).
(function () {
  const KEY = "dt.theme";
  const MODES = ["auto", "light", "dark"];
  const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) || "auto"; } catch { return "auto"; } };
  const apply = (mode) => {
    if (mode === "light" || mode === "dark") document.documentElement.dataset.theme = mode;
    else delete document.documentElement.dataset.theme;
  };
  apply(read());
  window.dtTheme = {
    MODES,
    get: read,
    set(mode) {
      try { localStorage.setItem(KEY, JSON.stringify(mode)); } catch { /* sin almacenamiento: solo esta sesión */ }
      apply(mode);
      window.dispatchEvent(new CustomEvent("dt:theme", { detail: mode }));
    },
    next() { const m = MODES[(MODES.indexOf(read()) + 1) % MODES.length]; this.set(m); return m; },
  };
})();

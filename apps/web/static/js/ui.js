// Piezas de interfaz comunes del shell (no forman parte del contrato de los plugins).
import { esc } from "./api.js";

export const icon = (name, cls = "i") => `<svg class="${cls}" aria-hidden="true"><use href="icons/sprite.svg#${name}"/></svg>`;

/**
 * Pestañas de una página: `#<base>/<id>`. Pinta la barra y llama al `render(el, app)` de la pestaña activa.
 * tabs = [{ id, label, icon?, render }]; la primera es la de por defecto.
 */
export async function renderTabs(view, app, base, tabs, current, intro = "") {
  const active = tabs.find((t) => t.id === current) || tabs[0];
  view.innerHTML = `${intro}<nav class="subtabs" aria-label="Apartados">${tabs.map((t) => `<a href="#${base}/${t.id}"
      ${t === active ? `class="on" aria-current="page"` : ""}>${t.icon ? icon(t.icon) : ""}<span>${esc(t.label)}</span></a>`).join("")}
    </nav><div class="tab-body"></div>`;
  await active.render(view.querySelector(".tab-body"), app);
}

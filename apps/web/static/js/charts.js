// Gráficas ECharts con los colores del tema (claro/oscuro) y limpieza al cambiar de página.
const live = new Set();

let probe = null;
/** Color ya resuelto de un token (los tokens usan light-dark(), que getPropertyValue devuelve sin resolver). */
export function cssVar(name) {
  if (!probe) {
    probe = document.createElement("span");
    probe.style.display = "none";
    document.body.appendChild(probe);
  }
  probe.style.color = `var(${name})`;
  return getComputedStyle(probe).color;
}

export const PALETTE = ["#4cc2ff", "#f2994a", "#6fcf97", "#eb5757", "#bb6bd9", "#f2c94c", "#56ccf2", "#9b9b9b", "#2d9cdb"];

export function chart(el, option) {
  const c = echarts.init(el, null, { renderer: "canvas" });
  const fg = cssVar("--fg"), muted = cssVar("--muted"), line = cssVar("--line");
  c.setOption({
    color: PALETTE,
    textStyle: { color: fg, fontFamily: "system-ui, sans-serif" },
    grid: { left: 48, right: 24, top: 36, bottom: 40, containLabel: true },
    tooltip: { trigger: "axis", backgroundColor: cssVar("--panel"), borderColor: line, textStyle: { color: fg } },
    legend: { top: 0, type: "scroll", textStyle: { color: muted } },
    ...option,
  });
  for (const axis of ["xAxis", "yAxis"]) {
    const list = [].concat(c.getOption()[axis] || []);
    if (list.length) {
      c.setOption({ [axis]: list.map(() => ({ axisLine: { lineStyle: { color: line } }, axisLabel: { color: muted },
        splitLine: { lineStyle: { color: line, opacity: 0.6 } } })) });
    }
  }
  const ro = new ResizeObserver(() => c.resize());
  ro.observe(el);
  live.add({ c, ro });
  return c;
}

export function disposeCharts() {
  for (const { c, ro } of live) { ro.disconnect(); c.dispose(); }
  live.clear();
}

export const timeAxis = (extra = {}) => ({ type: "time", ...extra });
export const valueAxis = (name, extra = {}) => ({ type: "value", name, scale: true, nameTextStyle: { color: cssVar("--muted") }, ...extra });

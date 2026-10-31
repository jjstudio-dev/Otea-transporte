import { api, esc, fmtTime, HIDDEN_VARS, MODEL_LABEL, qs, typeLabel, VAR_LABEL } from "../api.js";
import { chart, cssVar, timeAxis, valueAxis } from "../charts.js";

const RANGES = { "7d": 7, "30d": 30, "1a": 365, "5a": 365 * 5, "20a": 365 * 20, "todo": 365 * 90 };

export async function renderHistory(view, app) {
  const loc = app.location;
  if (!loc) { view.innerHTML = `<div class="card empty">Añade una ubicación para ver su historial.</div>`; return; }
  const vars = (await api(`/history/variables${qs({ location_id: loc.id })}`)).data;
  const obsVars = [...new Set(vars.observations.map((o) => o.variable))].filter((v) => !HIDDEN_VARS.has(v)).sort();
  const PREFERRED = ["temperature_2m_max", "temperature_2m", "precipitation_sum"];
  const defaultVar = PREFERRED.find((v) => obsVars.includes(v)) || obsVars[0];
  const thisYear = new Date().getUTCFullYear();
  view.innerHTML = `
  <div class="grid">
    <div class="card">
      <h2>Serie histórica <span class="right muted" id="seriesInfo"></span></h2>
      <div class="row">
        <select id="hVar">${obsVars.map((v) => `<option value="${esc(v)}" ${v === defaultVar ? "selected" : ""}>${esc(VAR_LABEL[v] || v)}</option>`).join("")}</select>
        <select id="hRange">${Object.keys(RANGES).map((r) => `<option ${r === "todo" ? "selected" : ""}>${r}</option>`).join("")}</select>
        <select id="hAgg"><option value="auto">Resolución automática</option><option value="raw">Original</option>
          <option value="day">Diaria</option><option value="month">Mensual</option><option value="year">Anual</option></select>
        <select id="hStat"><option value="avg">media</option><option value="max">máxima</option><option value="min">mínima</option>
          <option value="sum">suma</option></select>
        <label><input type="checkbox" id="hEvents" checked> Marcar eventos cercanos</label>
      </div>
      <div class="chart tall" id="hChart"></div>
    </div>
    <div class="card span-8">
      <h2>Comparar años con la normal 1991–2020</h2>
      <div class="row">
        <select id="cVar">${["temperature_2m_max", "temperature_2m_min", "temperature_2m_mean", "precipitation_sum",
          "wind_gusts_10m_max"].filter((v) => obsVars.includes(v)).map((v) => `<option value="${v}">${esc(VAR_LABEL[v] || v)}</option>`).join("")}</select>
        <input id="cYears" value="${thisYear},${thisYear - 1}" size="18" title="Años separados por comas">
        <button id="cGo">Comparar</button>
      </div>
      <div class="chart tall" id="cChart"></div>
    </div>
    <div class="card span-4"><h2>Récords de la ubicación</h2><div id="records" class="scroll"></div></div>
    <div class="card">
      <h2>¿Cómo cambió la previsión? <span class="right muted">cada emisión guardada de cada modelo</span></h2>
      <div class="row">
        <select id="eVar"><option value="temperature_2m">Temperatura</option><option value="precipitation">Precipitación</option>
          <option value="wind_gusts_10m">Rachas</option></select>
        <input id="eAt" type="datetime-local" step="3600">
        <span class="muted">(hora UTC)</span><button id="eGo">Ver evolución</button>
      </div>
      <div class="chart" id="eChart"></div>
    </div>
  </div>`;
  if (!obsVars.length) {
    document.getElementById("hChart").outerHTML = `<div class="empty">El histórico se está descargando (ERA5 desde 1940). Vuelve en un minuto.</div>`;
  } else {
    const draw = () => seriesChart(loc).catch((e) => (document.getElementById("seriesInfo").textContent = e.message));
    ["hVar", "hRange", "hAgg", "hStat", "hEvents"].forEach((id) => document.getElementById(id).addEventListener("change", draw));
    await draw();
  }
  document.getElementById("cGo").addEventListener("click", () => compareChart(loc));
  const tomorrow = new Date(Date.now() + 86400e3); tomorrow.setUTCHours(12, 0, 0, 0);
  document.getElementById("eAt").value = tomorrow.toISOString().slice(0, 16);
  document.getElementById("eGo").addEventListener("click", () => evolutionChart(loc));
  await Promise.allSettled([compareChart(loc), records(loc), evolutionChart(loc)]);
}

async function seriesChart(loc) {
  const v = document.getElementById("hVar").value;
  const days = RANGES[document.getElementById("hRange").value];
  let agg = document.getElementById("hAgg").value;
  if (agg === "auto") agg = days <= 30 ? "raw" : days <= 365 * 2 ? "day" : days <= 365 * 25 ? "month" : "month";
  const stat = document.getElementById("hStat").value;
  const from = new Date(Date.now() - days * 86400e3).toISOString();
  const data = (await api(`/history/series${qs({ location_id: loc.id, variable: v, from, agg, stat })}`)).data;
  document.getElementById("seriesInfo").textContent = `${data.points.length} puntos · ${agg === "raw" ? "original" : agg}`;
  const series = [{ name: VAR_LABEL[v] || v, type: "line", showSymbol: false, sampling: "lttb", data: data.points,
                    areaStyle: { opacity: 0.08 } }];
  if (document.getElementById("hEvents").checked) {
    const ev = (await api(`/events/near${qs({ location_id: loc.id, radius_km: loc.watch_radius_km, days })}`)).data;
    if (ev.length) {
      series.push({ name: "Eventos", type: "scatter", yAxisIndex: 1, symbolSize: (d) => 6 + Math.min(14, (d[2] || 1) * 2),
        itemStyle: { color: cssVar("--err"), opacity: 0.7 },
        tooltip: { trigger: "item", formatter: (p) => `${esc(p.data[3])}<br>${fmtTime(p.data[0], loc.timezone)}` },
        data: ev.map((e) => [e.started_at, 1, e.magnitude, `${typeLabel(e.type)}: ${e.title || ""} (${e.distance_km} km)`]) });
    }
  }
  chart(document.getElementById("hChart"), {
    xAxis: timeAxis(), yAxis: [valueAxis(""), { type: "value", show: false, min: 0, max: 1.2 }],
    dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 6 }], series,
  });
}

async function compareChart(loc) {
  const v = document.getElementById("cVar").value;
  if (!v) return;
  const years = document.getElementById("cYears").value;
  const data = (await api(`/history/compare${qs({ location_id: loc.id, variable: v, years })}`)).data;
  const band = data.normal_band;
  chart(document.getElementById("cChart"), {
    tooltip: { trigger: "axis", valueFormatter: (x) => (x == null ? "–" : Number(x).toFixed(1)) },
    xAxis: { type: "category", data: data.days, axisLabel: { interval: 30 } },
    yAxis: valueAxis(VAR_LABEL[v] || v),
    dataZoom: [{ type: "inside" }],
    legend: { top: 0, data: [`Normal ${data.normal} (p10–p90)`, "Mediana normal", ...Object.keys(data.years)] },
    series: [
      { name: "p10", type: "line", data: band.map((b) => b[1]), lineStyle: { opacity: 0 }, stack: "band", symbol: "none" },
      { name: `Normal ${data.normal} (p10–p90)`, type: "line", data: band.map((b) => (b[3] != null && b[1] != null ? b[3] - b[1] : null)),
        lineStyle: { opacity: 0 }, areaStyle: { color: cssVar("--muted"), opacity: 0.2 }, stack: "band", symbol: "none" },
      { name: "Mediana normal", type: "line", data: band.map((b) => b[2]), symbol: "none",
        lineStyle: { type: "dashed", color: cssVar("--muted") } },
      ...Object.entries(data.years).map(([y, pts]) => ({ name: y, type: "line", symbol: "none", data: pts.map((p) => p[1]) })),
    ],
  });
}

function fmtRecord(variable, v) {
  if (variable.startsWith("wind")) return `${(v * 3.6).toFixed(0)} km/h`;
  if (variable.startsWith("precipitation")) return `${v.toFixed(1)} mm`;
  return `${v.toFixed(1)} °C`;
}

async function records(loc) {
  const rec = (await api(`/history/records${qs({ location_id: loc.id })}`)).data;
  document.getElementById("records").innerHTML = rec.length ? rec.map((r) => `<h3 style="margin:8px 0 4px;font-size:14px">${esc(r.label)}</h3>
    <ol style="margin:0;padding-left:20px">${r.top.map((t) => `<li><b>${fmtRecord(r.variable, t.v)}</b> <small>${t.t.slice(0, 10)}</small></li>`).join("")}</ol>`).join("")
    : `<div class="empty">Sin histórico aún.</div>`;
}

async function evolutionChart(loc) {
  const variable = document.getElementById("eVar").value;
  const at = document.getElementById("eAt").value + ":00Z";
  const data = (await api(`/history/forecast-evolution${qs({ location_id: loc.id, variable, valid_at: at })}`)).data;
  const el = document.getElementById("eChart");
  const entries = Object.entries(data.models);
  if (!entries.length) { el.innerHTML = `<div class="empty">Aún no hay emisiones guardadas para esa hora.</div>`; return; }
  chart(el, {
    xAxis: timeAxis({ name: "emitida" }), yAxis: valueAxis(VAR_LABEL[variable] || variable),
    series: entries.map(([m, pts]) => ({ name: MODEL_LABEL[m] || m, type: "line", step: "end", data: pts })),
  });
}

// Adaptador V2 de previsión: conserva los cálculos y formatos del panel V1.
// Los widgets se seleccionan por tema; el resto vive en su sección propia.
import { api, compass, esc, fmtTime, MODEL_LABEL, qs, WMO } from '../js/api.js';
import { chart, timeAxis, valueAxis } from '../js/charts.js';
import { renderWidgets, widgetsOfTopic } from '../js/plugins.js';
import { fmtTemp, fmtWind, tempUnit, toTemp, windUnit } from '../js/prefs.js';

export async function renderWeatherDetails(view,app) {
 const loc=app.location;
 if(!loc){view.innerHTML='<div class="card empty">Añade una ubicación con el selector de arriba para ver la previsión.</div>';return;}
 view.innerHTML=`<div class="grid">
  <div class="span-4 stack"><div class="card" id="now"></div>
   <div class="card"><h2>Hoy por horas <span class="right muted" id="hoursInfo"></span></h2><div id="hours" class="hours" tabindex="0" aria-label="Previsión horaria"></div></div>
   <div class="card"><h2>Próximos 7 días</h2><div id="week" class="week"></div></div></div>
  <div class="card span-8"><h2>Comparar los modelos <span class="right muted" id="fcInfo"></span></h2><div class="chart tall" id="fcChart"></div><p class="attr">Temperatura y lluvia previstas. Selecciona los modelos en la leyenda para compararlos.</p></div>
  <div class="card"><h2>Previsión a 10 días y desacuerdo entre modelos</h2><div id="daily" class="scroll"></div></div>
  <div id="weatherWidgets" style="display:contents"></div>
 </div>`;
 const summary=(await api('/weather/summary?location_id='+encodeURIComponent(loc.id))).data;
 const jobs=[['now',()=>nowCard(loc,summary.current)],['hours',()=>todayHours(loc.timezone,{models:summary.hourly})],['week',()=>weekCard({models:summary.daily})],['fcChart',()=>forecastChart(loc.timezone,{models:summary.hourly})],['daily',()=>dailyTable({models:summary.daily})]];
 await Promise.all(jobs.map(async([id,render])=>{try{await render();}catch(e){view.querySelector('#'+id).innerHTML='<p class="err">'+esc(e.message)+'</p>';}}));
 await renderWidgets(view.querySelector('#weatherWidgets'),'tema-tiempo',{location:loc,app},widgetsOfTopic);
}

async function nowCard(loc, current) {
  const el = document.getElementById("now");
  let values = current;
  let at = values.temperature_2m?.observed_at;
  if (!at) {
    const live = (await api(`/x/open-meteo/current${qs({ lat: loc.lat, lon: loc.lon })}`)).data;
    values = Object.fromEntries(Object.entries(live.values).map(([k, v]) => [k, { value: v.value }]));
    at = live.observed_at;
  }
  const v = (k) => values[k]?.value;
  el.innerHTML = `<h2>Ahora <span class="right muted">${fmtTime(at, loc.timezone)}</span></h2>
    <div class="big">${fmtTemp(v("temperature_2m"), 1)} ${tempUnit()}</div>
    <div>${esc(WMO[v("weather_code")] ?? "")} · sensación ${fmtTemp(v("apparent_temperature"), 1)} ${tempUnit()}</div>
    <dl class="kv" style="margin-top:10px">
      <dt>Viento</dt><dd>${fmtWind(v("wind_speed_10m"))} ${windUnit()} ${compass(v("wind_direction_10m"))}
        · rachas ${fmtWind(v("wind_gusts_10m"))}</dd>
      <dt>Humedad</dt><dd>${v("relative_humidity_2m") ?? "–"} %</dd>
      <dt>Nubosidad</dt><dd>${v("cloud_cover") ?? "–"} %</dd>
      <dt>Precipitación</dt><dd>${v("precipitation") ?? "–"} mm</dd>
      <dt>Presión</dt><dd>${v("pressure_msl") ?? "–"} hPa</dd>
    </dl><div class="attr">Estimación del modelo (no medición)</div>`;
}

// Icono del código WMO (sin día/noche: la previsión no guarda is_day). Si un modelo no da el código,
// se deduce de la lluvia y la nubosidad.
function wmoIcon(code, { rain, cloud } = {}) {
  if (code == null) {
    if (rain > 0.2) return "🌧️";
    if (cloud == null) return rain === 0 ? "🌤️" : "·";
    return cloud > 85 ? "☁️" : cloud > 25 ? "⛅" : "☀️";
  }
  if (code === 0) return "☀️";
  if (code <= 2) return "🌤️";
  if (code === 3) return "☁️";
  if (code <= 48) return "🌫️";
  if (code <= 57) return "🌦️";
  if (code <= 67) return "🌧️";
  if (code <= 77) return "🌨️";
  if (code <= 82) return "🌦️";
  if (code <= 86) return "🌨️";
  return "⛈️";
}
const bestModel = (data) => data.models.best_match || Object.values(data.models)[0];
const valueAt = (d, v, t) => (d.series[v] || []).find((p) => p[0] === t)?.[1];
// Fecha y hora locales de la ubicación (no las del navegador)
const localParts = (iso, tz) => Object.fromEntries(new Intl.DateTimeFormat("es-ES", { timeZone: tz, year: "numeric",
  month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23" }).formatToParts(new Date(iso)).map((x) => [x.type, x.value]));

function todayHours(tz, data) {
  const el = document.getElementById("hours");
  const ref = bestModel(data);
  if (!ref) { el.innerHTML = `<div class="empty">Sin previsión todavía.</div>`; return; }
  const today = localParts(new Date().toISOString(), tz);
  const thisHour = Date.now() - 3600e3;
  const hours = (ref.series.temperature_2m || []).filter(([t]) => {
    const p = localParts(t, tz);
    return Date.parse(t) > thisHour && p.day === today.day && p.month === today.month;
  });
  document.getElementById("hoursInfo").textContent = hours.length ? `hasta las 23:00 · ${tz}` : "";
  if (!hours.length) { el.innerHTML = `<div class="empty">Ya no quedan horas de hoy en la previsión.</div>`; return; }
  el.innerHTML = hours.map(([t, temp]) => {
    const rain = valueAt(ref, "precipitation", t), wind = valueAt(ref, "wind_speed_10m", t);
    const code = valueAt(ref, "weather_code", t);
    return `<div class="hour" title="${esc(WMO[code] ?? "")}">
      <div class="muted">${localParts(t, tz).hour}h</div>
      <div class="ico" aria-label="${esc(WMO[code] ?? "")}">${wmoIcon(code, { rain, cloud: valueAt(ref, "cloud_cover", t) })}</div>
      <div><b>${fmtTemp(temp)}°</b></div>
      <div class="${rain > 0 ? "rain" : "muted"}">${rain == null ? "–" : rain > 0 ? rain.toFixed(1) + " mm" : "0"}</div>
      <div class="muted">${fmtWind(wind)} ${windUnit()}</div></div>`;
  }).join("");
}

function weekCard(data) {
  const el = document.getElementById("week");
  const ref = bestModel(data);
  if (!ref) { el.innerHTML = `<div class="empty">Sin previsión todavía.</div>`; return; }
  const days = (ref.series.temperature_2m_max || []).slice(0, 7).map(([t, max]) => ({
    t, max, min: valueAt(ref, "temperature_2m_min", t), rain: valueAt(ref, "precipitation_sum", t),
    code: valueAt(ref, "weather_code", t) }));
  const lo = Math.min(...days.map((d) => d.min ?? d.max)), hi = Math.max(...days.map((d) => d.max ?? d.min));
  const pos = (v) => (hi > lo ? ((v - lo) / (hi - lo)) * 100 : 50);
  el.innerHTML = days.map((d, i) => `<div class="day" title="${esc(WMO[d.code] ?? "")}">
      <span class="name">${i === 0 ? "Hoy" : esc(fmtTime(d.t, "UTC", { weekday: "short", day: "numeric" }))}</span>
      <span class="ico" aria-label="${esc(WMO[d.code] ?? "")}">${wmoIcon(d.code, { rain: d.rain })}</span>
      <span class="muted num">${d.min == null ? "–" : fmtTemp(d.min) + "°"}</span>
      <span class="range" aria-hidden="true"><i style="left:${pos(d.min ?? d.max)}%;right:${100 - pos(d.max ?? d.min)}%"></i></span>
      <span class="num"><b>${d.max == null ? "–" : fmtTemp(d.max) + "°"}</b></span>
      <span class="${d.rain > 0 ? "rain" : "muted"} num">${d.rain == null ? "–" : d.rain > 0 ? d.rain.toFixed(1) + " mm" : ""}</span>
    </div>`).join("");
}

function forecastChart(tz, data) {
  const models = Object.entries(data.models);
  const el = document.getElementById("fcChart");
  if (!models.length) { el.outerHTML = `<div class="empty">Descargando previsión… recarga en unos segundos.</div>`; return; }
  document.getElementById("fcInfo").textContent = `${models.length} modelos · emitida ${fmtTime(models[0][1].issued_at, tz)}`;
  const rainModel = data.models.best_match ? "best_match" : models[0][0];
  chart(el, {
    tooltip: { trigger: "axis", valueFormatter: (x) => (x == null ? "–" : Number(x).toFixed(1)) },
    xAxis: timeAxis(),
    yAxis: [valueAxis(tempUnit()), valueAxis("mm", { position: "right", min: 0, splitLine: { show: false } })],
    dataZoom: [{ type: "inside" }],
    series: [
      ...models.map(([m, d]) => ({ name: MODEL_LABEL[m] || m, type: "line", showSymbol: false, smooth: true,
        lineStyle: { width: m === "best_match" ? 3 : 1.5 },
        data: (d.series.temperature_2m || []).map(([t, c]) => [t, toTemp(c)]) })),
      { name: `Lluvia (${MODEL_LABEL[rainModel] || rainModel})`, type: "bar", yAxisIndex: 1, barMaxWidth: 6,
        itemStyle: { opacity: 0.6 }, data: data.models[rainModel].series.precipitation },
    ],
  });
}

async function dailyTable(data) {
  const el = document.getElementById("daily");
  const ref = data.models.best_match || Object.values(data.models)[0];
  if (!ref) { el.innerHTML = `<div class="empty">Sin previsión todavía.</div>`; return; }
  const others = Object.values(data.models);
  const at = (d, v, t) => (d.series[v] || []).find((p) => p[0] === t)?.[1];
  const rows = (ref.series.temperature_2m_max || []).map(([t, max]) => {
    const maxes = others.map((d) => at(d, "temperature_2m_max", t)).filter((x) => x != null);
    const spread = maxes.length > 1 ? (toTemp(Math.max(...maxes)) - toTemp(Math.min(...maxes))).toFixed(1) : "–";
    return `<tr><td>${fmtTime(t, "UTC", { weekday: "short", day: "numeric", month: "short" })}</td>
      <td>${esc(WMO[at(ref, "weather_code", t)] ?? "")}</td>
      <td><b>${fmtTemp(max, 1)}</b> / ${fmtTemp(at(ref, "temperature_2m_min", t), 1)} ${tempUnit()}</td>
      <td>${at(ref, "precipitation_sum", t)?.toFixed(1) ?? "–"} mm</td>
      <td>${fmtWind(at(ref, "wind_gusts_10m_max", t))} ${windUnit()}</td>
      <td title="Diferencia entre modelos en la máxima">±${spread}</td></tr>`;
  }).join("");
  el.innerHTML = `<table><thead><tr><th>Día</th><th>Cielo</th><th>Máx / mín</th><th>Lluvia</th><th>Rachas</th>
    <th title="Diferencia entre la máxima más alta y la más baja de los ${others.length} modelos">Desacuerdo</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

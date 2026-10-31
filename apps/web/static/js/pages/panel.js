import { api, compass, esc, fmtTime, MODEL_LABEL, qs, toast, WMO } from "../api.js";
import { chart, timeAxis, valueAxis } from "../charts.js";
import { renderDigest, renderNearby, renderWorld } from "../nearby.js";
import { renderWidgets } from "../plugins.js";
import { fmtTemp, fmtWind, tempUnit, toTemp, windUnit } from "../prefs.js";
import { icon } from "../ui.js";

export async function renderPanel(view, app) {
  const loc = app.location;
  if (!loc) { welcome(view, app); return; }
  const tz = loc.timezone;
  view.innerHTML = `
  <div class="grid">
    <div class="card banner" id="keyBanner" role="status" hidden></div>
    <section class="nearby card" id="digest" aria-label="Parte de hoy"></section>
    <section class="nearby card" id="nearby" aria-label="Lo importante cerca"><div class="skeleton"><i></i><i></i></div></section>
    <div class="span-4 stack">
      <div class="card" id="now"><h2>Ahora</h2><div class="muted">Cargando…</div></div>
      <div class="card"><h2>Hoy por horas <span class="right muted" id="hoursInfo"></span></h2>
        <div id="hours" class="hours" tabindex="0" aria-label="Previsión por horas de hoy"><div class="muted">Cargando…</div></div></div>
      <div class="card"><h2>7 días</h2><div id="week" class="week"><div class="muted">Cargando…</div></div></div>
    </div>
    <div class="card span-8"><h2>Próximos 7 días · temperatura por modelo y lluvia <span class="right muted" id="fcInfo"></span></h2>
      <div class="chart tall" id="fcChart"></div></div>
    <div class="card span-7"><h2>10 días</h2><div id="daily" class="scroll"></div></div>
    <div id="widgetSlot" style="display:contents"></div>
    <div id="world" style="grid-column:1/-1"></div>
    <div class="card"><div class="row"><b>${esc(loc.name)}</b><span class="muted">${esc([loc.admin1, loc.country].filter(Boolean).join(", "))}
      · ${loc.lat}, ${loc.lon} · ${loc.elevation_m ?? "?"} m · ${esc(tz)}</span><span class="spacer" style="flex:1"></span>
      <a href="mapa.html#${loc.lat},${loc.lon},8">Ver en el mapa</a>
      <button class="danger" id="delLoc">Eliminar ubicación</button></div>
      <div class="attr">Weather data by Open-Meteo.com (CC BY 4.0) · Terremotos USGS/EMSC · Eventos NASA EONET/GDACS · Aviones adsb.lol (ODbL) · Kp NOAA SWPC</div></div>
  </div>`;
  view.querySelector("#delLoc").addEventListener("click", () => {
    if (confirm(`¿Eliminar ${loc.name}? El historial guardado se conserva.`)) app.deleteLocation(loc.id);
  });
  // Todo lo del tiempo de la ubicación en una llamada; los widgets de los plugins llegan aparte
  const summary = api(`/weather/summary${qs({ location_id: loc.id })}`).then((r) => r.data);
  const hourly = summary.then((s) => ({ models: s.hourly }));
  const daily = summary.then((s) => ({ models: s.daily }));
  await Promise.allSettled([keyBanner(), summary.then((s) => nowCard(loc, s.current)), hourly.then((d) => todayHours(tz, d)),
                            daily.then((d) => weekCard(d)), hourly.then((d) => forecastChart(tz, d)),
                            daily.then((d) => dailyTable(d)), renderNearby(view.querySelector("#nearby"), app), renderDigest(view.querySelector("#digest"), app),
                            renderWorld(view.querySelector("#world")),
                            renderWidgets(view.querySelector("#widgetSlot"), "panel", { location: loc, app })]);
}

// Primer arranque: sin región fija (cada instancia es de una persona, esté donde esté). Búsqueda en cualquier
// lugar del mundo o la posición del dispositivo; después, Ajustes → Addons dice qué fuentes cubren esa zona.
function welcome(view, app) {
  view.innerHTML = `<div class="welcome card">
    <span class="badge-ico lg" style="--cat:var(--cat-tiempo)">${icon("tiempo", "i lg")}</span>
    <h1>Bienvenido a Otea</h1>
    <p class="muted">Empieza por la ubicación que quieres vigilar: tu casa, tu pueblo o donde vas a viajar. Luego puedes añadir
      todas las que quieras.</p>
    <div class="welcome-search"><input id="wSearch" placeholder="Busca una ciudad o un pueblo…" autocomplete="off" aria-label="Buscar lugar">
      <div id="wResults" class="list"></div></div>
    <p><button type="button" id="wGeo">${icon("lugar")} Usar mi posición</button></p>
    <p class="attr">Al añadirla se descargan los modelos de previsión, la calidad del aire y el histórico diario desde 1940.
      Los avisos y el resto de fuentes se ajustan solos a la zona.</p></div>`;
  const input = view.querySelector("#wSearch"), out = view.querySelector("#wResults");
  let timer;
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) { out.innerHTML = ""; return; }
    timer = setTimeout(async () => {
      try {
        const places = (await api(`/geocode${qs({ q, count: 6 })}`)).data;
        out.innerHTML = places.length ? places.map((pl, k) => `<li><button type="button" class="link" data-k="${k}">
          <b>${esc(pl.name)}</b> <span class="muted">${esc([pl.admin1, pl.country].filter(Boolean).join(", "))}</span></button></li>`).join("")
          : `<li class="muted">Sin resultados.</li>`;
        out.querySelectorAll("[data-k]").forEach((b) => b.addEventListener("click", () => app.addLocation(places[+b.dataset.k])));
      } catch (e) { out.innerHTML = `<li class="err">${esc(e.message)}</li>`; }
    }, 300);
  });
  input.focus();
  view.querySelector("#wGeo").addEventListener("click", () => {
    if (!navigator.geolocation) { toast("Este navegador no da la posición."); return; }
    navigator.geolocation.getCurrentPosition(
      (pos) => app.addLocation({ name: "Mi ubicación", lat: +pos.coords.latitude.toFixed(4), lon: +pos.coords.longitude.toFixed(4),
                                 timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" }),
      (err) => toast(`No se pudo obtener la posición: ${err.message}`, 5000), { timeout: 15000 });
  });
}

// Aviso de mantenimiento: keys que caducan en 14 días o ya caducaron
async function keyBanner() {
  const keys = (await api("/keys")).data.filter((k) => ["warn", "urgent", "expired"].includes(k.status));
  const el = document.getElementById("keyBanner");
  if (!keys.length) return;
  const worst = keys.some((k) => k.status !== "warn") ? "err" : "warn";
  el.classList.add(worst);
  el.innerHTML = `<b>🔑 ${keys.length === 1 ? "Una key necesita" : `${keys.length} keys necesitan`} renovarse:</b> ${keys.map((k) =>
    `${esc(k.label || k.name)} ${k.status === "expired" ? "caducó" : "caduca"} el ${esc(k.expires_at.slice(0, 10))}
     ${k.renew_url ? `(<a href="${esc(k.renew_url)}" target="_blank" rel="noopener">pedir otra</a>)` : ""}`).join(" · ")}
    <a href="#ajustes/fuentes" style="margin-left:8px">Ver keys</a>`;
  el.hidden = false;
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

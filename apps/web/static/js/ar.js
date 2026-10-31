// Cielo AR: la cámara trasera con el Sol, la Luna, la ISS y el viento colocados donde están ahora (acimut y elevación
// calculados en el servidor con skyfield: /v1/x/astro/sky-now). La orientación sale de los sensores del móvil; sin ellos
// (ordenador) se gira arrastrando. Todo ocurre en este dispositivo: la imagen de la cámara no sale de él.
import { api, esc, qs } from "./api.js";

const $ = (id) => document.getElementById(id);
const RAD = Math.PI / 180, DEG = 180 / Math.PI;
const CARD16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO"];
const cardinal = (az) => CARD16[Math.round((((az % 360) + 360) % 360) / 22.5) % 16];
const wrap = (d) => ((((d + 180) % 360) + 360) % 360) - 180;
const fmt1 = (n) => Number(n).toLocaleString("es-ES", { maximumFractionDigits: 1 });

const S = {
  lat: null, lon: null, place: "",
  f: [0, 1, 0],                          // hacia dónde mira la cámara trasera (este, norte, arriba), suavizado
  sensor: false, manual: { heading: 0, elev: 20 },
  fov: 50,                               // ángulo horizontal de la cámara en vertical (retrato); se ajusta con el deslizador
  sky: null, wind: null, marks: {},
};

/** Hacia dónde apunta la cámara trasera, de alpha/beta/gamma (W3C: rotación Z-X'-Y''); acimut 0° = norte. */
function cameraFromAngles(alpha, beta, gamma) {
  const a = alpha * RAD, b = beta * RAD, g = gamma * RAD;
  return [
    -(Math.cos(a) * Math.sin(g) + Math.sin(a) * Math.sin(b) * Math.cos(g)),
    -(Math.sin(a) * Math.sin(g) - Math.cos(a) * Math.sin(b) * Math.cos(g)),
    -(Math.cos(b) * Math.cos(g)),
  ];
}
function onOrientation(e) {
  if (e.alpha == null || e.beta == null || e.gamma == null) return;
  // iOS no da alpha absoluto, pero sí el rumbo de la brújula
  const alpha = typeof e.webkitCompassHeading === "number" ? 360 - e.webkitCompassHeading : e.alpha;
  const f = cameraFromAngles(alpha, e.beta, e.gamma);
  S.f = S.sensor ? S.f.map((v, i) => v + (f[i] - v) * 0.25) : f;      // suavizado: la brújula tiembla
  if (!S.sensor && /brújula/i.test($("status").textContent)) setStatus("");
  S.sensor = true;
}
function view() {
  if (!S.sensor) return S.manual;
  const [e, n, u] = S.f;
  return { heading: (Math.atan2(e, n) * DEG + 360) % 360, elev: Math.asin(Math.max(-1, Math.min(1, u / Math.hypot(e, n, u)))) * DEG };
}

/** Posición en pantalla de un punto del cielo (proyección plana con perspectiva). `visible` si cae dentro. */
function project(az, el, v) {
  const W = innerWidth, H = innerHeight, hf = S.fov * RAD, vf = 2 * Math.atan(Math.tan(hf / 2) * H / W);
  const dx = wrap(az - v.heading), dy = el - v.elev;
  const x = W / 2 + (Math.abs(dx) < 89 ? Math.tan(dx * RAD) / Math.tan(hf / 2) * (W / 2) : Math.sign(dx) * 1e5);
  const y = H / 2 - (Math.abs(dy) < 89 ? Math.tan(dy * RAD) / Math.tan(vf / 2) * (H / 2) : Math.sign(dy) * 1e5);
  return { x, y, dx, dy, visible: x > 0 && x < W && y > 0 && y < H };
}

function mark(id, cls, label) {
  if (!S.marks[id]) {
    const el = document.createElement("div");
    el.className = `mk ${cls}`;
    el.innerHTML = `<i></i><span></span>`;
    $("marks").append(el);
    S.marks[id] = el;
  }
  const el = S.marks[id];
  el.querySelector("span").textContent = label;
  return el;
}
function place(el, p) {
  const W = innerWidth, H = innerHeight, m = 28;
  const x = Math.max(m, Math.min(W - m, p.x)), y = Math.max(m + 36, Math.min(H - 150, p.y));
  el.style.left = `${x}px`; el.style.top = `${y}px`;
  el.classList.toggle("off", !p.visible);
}

function draw() {
  const v = view(), W = innerWidth;
  const hz = project(v.heading, 0, v);
  $("horizon").style.top = `${hz.y}px`;
  $("horizon").style.display = hz.y > -10 && hz.y < innerHeight + 10 ? "block" : "none";
  $("heading").textContent = `${cardinal(v.heading)} ${Math.round(v.heading)}° · elev. ${Math.round(v.elev)}°`;
  [["N", 0], ["E", 90], ["S", 180], ["O", 270]].forEach(([name, az]) => {
    const p = project(az, 0, v);
    if (p.visible) { place(mark(`c${name}`, "card", name), p); S.marks[`c${name}`].style.display = ""; }
    else if (S.marks[`c${name}`]) S.marks[`c${name}`].style.display = "none";
  });
  if (S.sky) {
    const { sun, moon, satellite } = S.sky;
    const items = [["sun", "sun", "Sol", sun], ["moon", "moon", "Luna", moon]];
    if (satellite) items.push(["sat", `sat${satellite.sunlit ? "" : " dark"}`, satellite.name || "Satélite", satellite]);
    for (const [id, cls, name, o] of items) {
      const p = project(o.azimuth_deg, o.elevation_deg, v), el = mark(id, cls, name);
      el.className = `mk ${cls}${p.visible ? "" : " off"}${o.elevation_deg < 0 ? " below" : ""}`;
      const hint = p.visible ? "" : ` ${p.dx > 0 ? "▸" : "◂"}`;
      el.querySelector("span").textContent = o.elevation_deg < 0 ? `${name} (bajo el horizonte)${hint}` : `${name}${hint}`;
      place(el, p);
    }
  }
  if (S.wind) $("windArrow").style.transform = `rotate(${S.wind.to - v.heading}deg)`;
  requestAnimationFrame(draw);
}

function renderPanel() {
  const rows = [];
  if (S.sky) {
    const { sun, moon, satellite } = S.sky;
    const pos = (o) => `${fmt1(o.elevation_deg)}° de elevación, hacia el ${cardinal(o.azimuth_deg)} (${Math.round(o.azimuth_deg)}°)`;
    rows.push(`<li>☀ <b>Sol</b>: ${sun.elevation_deg < 0 ? "bajo el horizonte" : pos(sun)}</li>`);
    rows.push(`<li>☾ <b>Luna</b> (${moon.illumination_pct} % iluminada): ${moon.elevation_deg < 0 ? "bajo el horizonte" : pos(moon)}</li>`);
    if (satellite) {
      rows.push(`<li>◆ <b>${esc(satellite.name || "Satélite")}</b>: ${satellite.elevation_deg < 0 ? "bajo el horizonte"
        : `${pos(satellite)}, ${satellite.sunlit ? "iluminada por el Sol" : "en sombra"}`}</li>`);
    }
  }
  $("objects").innerHTML = rows.join("");
  $("where").textContent = S.lat == null ? "" : `${S.place} · ${S.lat.toFixed(3)}, ${S.lon.toFixed(3)}`;
}
const setStatus = (t) => { $("status").textContent = t || ""; };

async function loadSky() {
  try {
    S.sky = (await api(`/x/astro/sky-now${qs({ lat: S.lat.toFixed(4), lon: S.lon.toFixed(4) })}`)).data;
    setStatus("");
  } catch (e) {
    setStatus(e?.status === 503
      ? "El cálculo del cielo aún no está listo (el addon «astro» descarga la efeméride la primera vez)."
      : "No se pudo calcular la posición del cielo.");
  }
  renderPanel();
}
async function loadWind() {
  try {
    const v = (await api(`/x/open-meteo/current${qs({ lat: S.lat.toFixed(4), lon: S.lon.toFixed(4) })}`)).data.values;
    const dir = v.wind_direction_10m?.value, speed = v.wind_speed_10m?.value;
    if (dir == null || speed == null) throw new Error("sin viento");
    S.wind = { from: dir, to: (dir + 180) % 360, speed };
    $("wind").hidden = false;
    $("windText").textContent = `Viento ${fmt1(speed)} m/s del ${cardinal(dir)}`;
  } catch { S.wind = null; $("wind").hidden = true; }
}

/** Tu posición; si no hay permiso, la primera ubicación guardada. */
async function locate() {
  try {
    const pos = await new Promise((ok, fail) => navigator.geolocation.getCurrentPosition(ok, fail, { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 }));
    Object.assign(S, { lat: pos.coords.latitude, lon: pos.coords.longitude, place: "Tu posición" });
    return;
  } catch { /* sin permiso o sin GPS: se usa una ubicación guardada */ }
  const loc = (await api("/locations")).data?.[0];
  if (!loc) throw new Error("Sin posición: permite la ubicación o añade una ubicación en Otea.");
  Object.assign(S, { lat: loc.lat, lon: loc.lon, place: loc.name || "Ubicación guardada" });
}

async function startCamera() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
    $("cam").srcObject = stream;
  } catch { /* sin cámara o sin permiso: queda el fondo de cielo */ return false; }
  return true;
}
/** Activa la brújula. Devuelve false si el permiso se denegó (iOS lo pide con un gesto; un ordenador sin sensores también). */
async function startSensors() {
  const Orient = window.DeviceOrientationEvent;
  if (Orient && typeof Orient.requestPermission === "function") {
    try { if ((await Orient.requestPermission()) !== "granted") return false; } catch { return false; }
  }
  window.addEventListener("ondeviceorientationabsolute" in window ? "deviceorientationabsolute" : "deviceorientation", onOrientation);
  return true;
}

function enableDrag() {
  let last = null;
  addEventListener("pointerdown", (e) => { if (!e.target.closest("#panel")) last = { x: e.clientX, y: e.clientY }; });
  addEventListener("pointerup", () => { last = null; });
  addEventListener("pointermove", (e) => {
    if (!last || S.sensor) return;
    const k = S.fov / innerWidth;
    S.manual.heading = (S.manual.heading - (e.clientX - last.x) * k + 360) % 360;
    S.manual.elev = Math.max(-80, Math.min(89, S.manual.elev + (e.clientY - last.y) * k));
    last = { x: e.clientX, y: e.clientY };
  });
}

$("fov").addEventListener("input", () => { S.fov = Number($("fov").value); $("fovOut").textContent = `${S.fov}°`; });
$("go").addEventListener("click", async () => {
  $("go").disabled = true;
  $("startMsg").textContent = "Pidiendo permisos…";
  const [cam, compass] = await Promise.all([startCamera(), startSensors()]);
  try { await locate(); } catch (e) { $("startMsg").textContent = e.message; $("go").disabled = false; return; }
  $("start").hidden = true; $("hud").hidden = false;
  if (!cam) setStatus("Sin cámara: se ve un fondo de cielo. Las marcas siguen siendo correctas.");
  setTimeout(() => {
    if (!S.sensor) setStatus((cam ? "" : "Sin cámara. ") + (compass ? "Sin brújula: " : "Brújula no disponible o sin permiso: ") + "arrastra para girar.");
  }, 1500);
  enableDrag(); draw();
  loadSky(); loadWind();
  setInterval(loadSky, 10000); setInterval(loadWind, 300000);
});

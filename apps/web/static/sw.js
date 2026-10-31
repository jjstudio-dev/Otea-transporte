// Service worker del modo emergencia: la página emergencia.html y sus datos funcionan sin conexión.
// Solo toca una lista cerrada de recursos; para ellos va primero a la red y, si falla, sirve lo último guardado.
const CACHE = "dt-emergencia-v1";
const SHELL = ["emergencia.html", "css/app.css", "js/theme.js", "js/emergency.js", "js/api.js", "icons/sprite.svg"];
const DATA = [/^\/v1\/locations$/, /^\/v1\/nearby$/, /^\/v1\/digest$/, /^\/v1\/x\/city-info\/[^/]+$/];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith("dt-emergencia-") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function handled(url) {
  if (url.origin !== self.location.origin) return false;
  const path = url.pathname.replace(/^\//, "");
  return SHELL.includes(path) || DATA.some((re) => re.test(url.pathname));
}

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || !handled(url)) return;
  e.respondWith(fetch(e.request).then((resp) => {
    if (resp.ok) { const copy = resp.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); }
    return resp;
  }).catch(() => caches.match(e.request).then((hit) => hit || new Response(JSON.stringify(
    { error: { code: "OFFLINE", message: "Sin conexión y sin copia guardada" } }),
    { status: 503, headers: { "content-type": "application/json" } }))));
});

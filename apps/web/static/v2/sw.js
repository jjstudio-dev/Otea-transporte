// Alcance exclusivo /v2/. Nunca elimina cachés del panel original ni de otras apps.
const CACHE='otea-v2-emergency-2';
const SHELL=['/v2/emergencia.html','/v2/foundation.css','/v2/panel.css','/v2/workspace.css','/v2/suite.css','/v2/theme-boot.js','/v2/emergency.js','/v2/assets/mark.svg','/css/app.css','/js/api.js'];
const DATA=[/^\/v1\/locations$/, /^\/v1\/nearby$/, /^\/v1\/x\/city-info\/[^/]+$/];
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('otea-v2-emergency-')&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
 const url=new URL(e.request.url);
 if(e.request.method!=='GET'||url.origin!==self.location.origin)return;
 if(!SHELL.includes(url.pathname)&&!DATA.some(re=>re.test(url.pathname)))return;
 e.respondWith((async()=>{
  const cache=await caches.open(CACHE);
  try{const response=await fetch(e.request);if(response.ok)await cache.put(e.request,response.clone());return response;}
  catch{
   const cached=await cache.match(e.request);
   if(!cached)return new Response(JSON.stringify({error:{code:'OFFLINE',message:'Sin conexión y sin copia guardada'}}),{status:503,headers:{'Content-Type':'application/json'}});
   if(url.pathname.startsWith('/v1/')){const body=await cached.json();body.meta={...body.meta,offline:true};return new Response(JSON.stringify(body),{headers:{'Content-Type':'application/json'}});}
   return cached;
  }
 })());
});

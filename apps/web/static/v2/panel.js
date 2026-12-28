import { PREPARATION_ITEMS as kit } from './sections.js';
import { initializeWorkspace } from './workspace.js';
// Panel V2: lectura de la API existente y preferencias aisladas del panel original.
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
 grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 sun:'M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5L19 19 M5 19l1.5-1.5 M17.5 6.5L19 5 M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
 cloud:'M7 18a5 5 0 1 1 .7-9.95A6 6 0 0 1 19 10a4 4 0 0 1 0 8Z',
 rain:'M6 15a4 4 0 1 1 1-7.9A5 5 0 0 1 17 8a3.5 3.5 0 0 1 1 7 M8 18l-1 3 M13 18l-1 3 M18 18l-1 3',
 map:'M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2Z M9 3v16 M15 5v16',
 shield:'M12 3l8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z M8 12l3 3 5-6',
 bag:'M8 7V5a4 4 0 0 1 8 0v2 M6 7h12l2 14H4Z M9 13h6 M12 10v6',
 history:'M3 10a9 9 0 1 1 1 7 M3 4v6h6 M12 7v5l3 2',
 sliders:'M4 5h16 M4 12h16 M4 19h16 M8 3v4 M16 10v4 M10 17v4',
 'arrow-left':'M20 12H4 M10 6l-6 6 6 6', 'arrow-right':'M4 12h16 M14 6l6 6-6 6',
 'arrow-up':'M6 18L18 6 M6 6h12v12',refresh:'M20 7a9 9 0 0 0-15-2L2 8 M2 2v6h6 M4 17a9 9 0 0 0 15 2l3-3 M16 16h6v6',
 moon:'M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11',pin:'M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z M14 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
 chevron:'M6 9l6 6 6-6',wind:'M3 8h12a3 3 0 1 0-3-3 M3 12h16a3 3 0 1 1-3 3 M3 16h6a3 3 0 1 1-3 3',
 drop:'M12 2S5 10 5 15a7 7 0 0 0 14 0c0-5-7-13-7-13Z M8 15a4 4 0 0 0 4 4',
 thermometer:'M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0Z M12 8v9',
 chart:'M3 3v18h18 M6 15l4-5 4 3 6-7',life:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M5.6 5.6l3.6 3.6 M14.8 14.8l3.6 3.6 M5.6 18.4l3.6-3.6 M14.8 9.2l3.6-3.6',
 gauge:'M4 19a10 10 0 1 1 16 0 M12 14l5-6 M5 12h2 M12 4v2 M17 12h2',close:'M6 6l12 12 M18 6L6 18',search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0 M15 15l6 6',check:'M5 12l4 4L19 6',alert:'M12 3l10 18H2Z M12 9v5 M12 17v.1',train:'M7 3h10a2 2 0 0 1 2 2v9a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V5a2 2 0 0 1 2-2Z M5 11h14 M8 21l2-4 M16 21l-2-4'
};
const icon = name => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name] || paths.cloud}"/></svg>`;
function icons(root = document) { root.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon); }); }
const read = (key, fallback) => { try { return JSON.parse(localStorage.getItem('otea.v2.' + key)) ?? fallback; } catch { return fallback; } };
function save(key, value) { try { localStorage.setItem('otea.v2.' + key, JSON.stringify(value)); } catch { toast('El navegador no permite guardar tus preferencias.'); } }
const prefs = read('preferences', { theme:'dark', unit:'c', motion:false });
const state = { locations:[], location:null, weather:null, nearby:null, range:'hourly', metric:'temperature', model:'best_match', generation:0, envelopes:[], error:false };
const sky = {0:'Despejado',1:'Poco nuboso',2:'Nubes y claros',3:'Cubierto',45:'Niebla',48:'Niebla con escarcha',51:'Llovizna débil',53:'Llovizna',55:'Llovizna intensa',56:'Llovizna helada',57:'Llovizna helada intensa',61:'Lluvia débil',63:'Lluvia',65:'Lluvia intensa',66:'Lluvia helada',67:'Lluvia helada intensa',71:'Nieve débil',73:'Nieve',75:'Nieve intensa',77:'Granos de nieve',80:'Chubascos',81:'Chubascos',82:'Chubascos fuertes',85:'Chubascos de nieve',86:'Chubascos de nieve fuertes',95:'Tormenta',96:'Tormenta con granizo',99:'Tormenta con granizo fuerte'};
const modelNames = {best_match:'Mejor modelo · Open-Meteo',ecmwf_ifs025:'ECMWF IFS',ecmwf_aifs025_single:'ECMWF AIFS',icon_eu:'ICON-EU',gfs_seamless:'GFS',meteofrance_arome_france_hd:'AROME HD',meteofrance_arpege_europe:'ARPEGE',ukmo_global_deterministic_10km:'UKMO'};
const number = (v, digits=0) => v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toLocaleString('es-ES',{maximumFractionDigits:digits});
const convert = v => v == null ? null : prefs.unit === 'f' ? v*9/5+32 : v;
const temp = v => number(convert(v));
const unit = () => prefs.unit === 'f' ? '°F' : '°C';
const time = (t, opts={hour:'2-digit',minute:'2-digit'}) => { if (!t || !Number.isFinite(Date.parse(t))) return '—'; return new Date(t).toLocaleString('es-ES',{timeZone:state.location?.timezone || 'Europe/Madrid',...opts}); };
const localDay = () => { const parts = Object.fromEntries(new Intl.DateTimeFormat('en',{timeZone:state.location?.timezone || 'Europe/Madrid',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date()).map(p=>[p.type,p.value])); return `${parts.year}-${parts.month}-${parts.day}`; };
const at = (series, variable, t) => (series?.[variable] || []).find(p => p[0] === t)?.[1] ?? null;
const weatherIcon = code => code == null ? 'cloud' : code < 3 ? 'sun' : code < 50 ? 'cloud' : 'rain';
const degrees = v => v == null ? '—' : ['N','NE','E','SE','S','SO','O','NO'][Math.round(v /45)%8];
let toastTimer;
function toast(message) { $('#toast').textContent=message; $('#toast').hidden=false; clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('#toast').hidden=true,4000); }
async function api(path, signal) {
 const response = await fetch('/v1'+path,{signal,headers:{Accept:'application/json'}});
 if(response.status===401) { location.href='../login.html?next='+encodeURIComponent(location.pathname+location.search); throw new Error('Inicia sesión para consultar los datos.'); }
 const body = await response.json();
 if(!response.ok) throw new Error(body?.error?.message || `La fuente no responde (${response.status}).`);
 return body;
}
function applyPrefs() {
 document.documentElement.dataset.theme=prefs.theme;
 document.documentElement.dataset.motion=prefs.motion?'reduced':'normal';
 $('#themeSelect').value=prefs.theme; $('#motionToggle').checked=prefs.motion;
 $('#themeButton').innerHTML=icon(prefs.theme==='dark'?'sun':'moon');
 if(state.weather) renderWeather();
 window.dispatchEvent(new Event('otea:appearance'));
}
// Fondo del tiempo: foto del municipio (Commons, vía city-info), foto propia por ubicación (IndexedDB) o el paisaje de Otea.
const bgDb = () => new Promise((ok, ko) => { const r = indexedDB.open('otea.v2', 1); r.onupgradeneeded = () => r.result.createObjectStore('bg'); r.onsuccess = () => ok(r.result); r.onerror = () => ko(r.error); });
async function bgOp(mode, fn) { try { const db = await bgDb(); return await new Promise(ok => { const q = fn(db.transaction('bg', mode).objectStore('bg')); q.onsuccess = () => ok(q.result ?? null); q.onerror = () => ok(null); }); } catch { return null; } }
const bgGet = id => bgOp('readonly', s => s.get(id));
const bgPut = (id, blob) => bgOp('readwrite', s => s.put(blob, id));
const bgDel = id => bgOp('readwrite', s => s.delete(id));
let bgToken = 0, bgUrl = null, bgVersion = 0, bgShown = '';
async function shrinkPhoto(file, max = 1920) {
 const bmp = await createImageBitmap(file); const k = Math.min(1, max / Math.max(bmp.width, bmp.height));
 const c = document.createElement('canvas'); c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
 c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
 return new Promise((ok, ko) => c.toBlob(b => b ? ok(b) : ko(new Error('foto no válida')), 'image/jpeg', 0.85));
}
async function applyHeroBg() {
 const el = $('#heroLandscape'), loc = state.location, mode = prefs.bg || 'city';
 if (!el) return;
 const key = [loc?.id, mode, bgVersion].join('|'); if (key === bgShown) return;
 const token = ++bgToken; let url = null, credit = null, own = false;
 if (mode !== 'default' && mode !== 'none' && loc) {
  if (mode === 'mine') { const blob = await bgGet(loc.id); if (blob) { url = URL.createObjectURL(blob); own = true; } }
  if (!url) {
   try {
    const r = await fetch(`/v1/x/city-info/${encodeURIComponent(loc.id)}/image`);
    if (r.ok && (r.headers.get('content-type') || '').startsWith('image/')) {
     url = URL.createObjectURL(await r.blob());
     credit = (await api(`/x/city-info/${encodeURIComponent(loc.id)}`).catch(() => null))?.data?.place?.image_credit || null;
    }
   } catch { /* sin addon city-info o sin red: se queda el paisaje de Otea */ }
  }
 }
 if (token !== bgToken) { if (url) URL.revokeObjectURL(url); return; }
 if (bgUrl) URL.revokeObjectURL(bgUrl); bgUrl = url; bgShown = key;
 el.style.backgroundImage = url ? `url("${url}")` : '';
 if (url) el.dataset.photo = 'on'; else if (mode === 'none') el.dataset.photo = 'none'; else delete el.dataset.photo;
 const c = $('#heroCredit');
 c.hidden = !credit; c.textContent = '';
 if (credit) { c.append('Foto: ' + (credit.author || 'Wikimedia Commons') + (credit.license ? ' · ' + credit.license : '')); }
 $('#bgSelect').value = mode; $('#bgCity').textContent = loc?.name || 'esta ubicación';
 $('#bgClear').hidden = !(loc && await bgGet(loc.id));
 if (own) $('#bgClear').hidden = false;
}
async function setOwnPhoto(file) {
 if (!file || !state.location) return;
 try { await bgPut(state.location.id, await shrinkPhoto(file)); prefs.bg = 'mine'; save('preferences', prefs); bgVersion++; await applyHeroBg(); toast('Foto guardada solo en este navegador.'); }
 catch { toast('No se ha podido usar esa foto.'); }
}
$('#bgSelect').addEventListener('change', e => { prefs.bg = e.target.value; save('preferences', prefs); applyHeroBg(); });
$('#bgUploadBtn').addEventListener('click', () => $('#bgUpload').click());
$('#bgCameraBtn').addEventListener('click', () => $('#bgCamera').click());
['bgUpload', 'bgCamera'].forEach(id => $('#' + id).addEventListener('change', e => { setOwnPhoto(e.target.files[0]); e.target.value = ''; }));
$('#bgClear').addEventListener('click', async () => { await bgDel(state.location.id); bgVersion++; await applyHeroBg(); toast('Foto quitada.'); });
function setNotice(message) { $('#notice').textContent=message; $('#notice').hidden=!message; }
function setConnection(text, offline=false) { $('#connection').innerHTML=`<span class="status-dot"></span>${esc(text)}`; $('#connection').classList.toggle('offline',offline); }
function renderLocation() {
 const loc=state.location;
 $('#selectedLocation').textContent=loc?.name || 'Seleccionar ubicación';
 $('#weatherTitle').textContent=loc?.name || 'Tu ubicación';
 $('#coordinates').textContent=loc ? `${loc.admin1 || ''} · ${number(loc.lat,2)}°, ${number(loc.lon,2)}°` : 'Añade una ubicación para empezar.';
 $('#riskRadius').textContent=loc ? `RADIO ${number(loc.watch_radius_km || 300)} KM` : 'CERCA DE TI';
 $('#dateLabel').textContent=time(new Date().toISOString(),{weekday:'long',day:'numeric',month:'long',year:'numeric'});
 const href=loc?`mapa.html#${loc.lat},${loc.lon},8`:'mapa.html';
 ['navMap','heroMap'].forEach(id=>$('#'+id).href=href);
 applyHeroBg();
}
function resetWeather() {
 $('#temperature').innerHTML='—<sup>°</sup>';
 $('#condition').textContent='Sin datos actuales'; $('#feels').textContent='Esperando datos del servidor';
 for(const id of ['heroWind','heroHumidity','heroRange']) $('#'+id).textContent='—';
 $('#weatherSource').textContent='Sin datos';
 $('#chart').innerHTML='<p class="empty">No hay previsión disponible para esta ubicación.</p>'; $('#hourStrip').innerHTML='';
 $('#modelSelect').innerHTML='<option value="">Sin modelos</option>'; $('#modelSelect').disabled=true;
 $('#forecastInfo').textContent='Sin previsión disponible';
}
function renderWeather() {
 const w=state.weather; if(!w) return;
 const val=k=>w.current?.[k]?.value ?? null;
 const daily=w.daily?.best_match || Object.values(w.daily || {})[0];
 const d=Object.fromEntries(Object.entries(daily?.series || {}).map(([key,points])=>[key,points.filter(([t])=>t.slice(0,10)>=localDay())]));
 $('#temperature').innerHTML=`${temp(val('temperature_2m'))}<sup>°</sup>`;
 $('#condition').textContent=sky[val('weather_code')] || 'Estado del cielo no disponible';
 $('#feels').textContent=`Sensación de ${temp(val('apparent_temperature'))}${unit()} · estimación del modelo`;
 $('#heroWind').textContent=`${number(val('wind_speed_10m')==null?null:val('wind_speed_10m')*3.6,1)} km/h ${degrees(val('wind_direction_10m'))}`;
 $('#heroHumidity').textContent=`${number(val('relative_humidity_2m'))} %`;
 $('#heroRange').textContent=`${temp(d.temperature_2m_max?.[0]?.[1])}° / ${temp(d.temperature_2m_min?.[0]?.[1])}°`;
 const observed=w.current?.temperature_2m?.observed_at;
 const stale=observed && Date.now()-Date.parse(observed)>3*3600000;
 $('#weatherSource').textContent=observed?`${stale?'Dato anterior · ':''}${time(observed,{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}`:'Sin dato actual';
 $('#weatherOrb').className=`weather-orb ${val('weather_code')===0?'clear':val('weather_code')>=3?'overcast':''}`;
 $('#weatherOrb').hidden=val('weather_code')==null;
 const models=Object.keys(w[state.range] || {});
 if(!models.includes(state.model)) state.model=models.includes('best_match')?'best_match':models[0];
 $('#modelSelect').innerHTML=models.length?models.map(k=>`<option value="${esc(k)}">${esc(modelNames[k] || k)}</option>`).join(''):'<option value="">Sin modelos</option>';
 $('#modelSelect').disabled=!models.length; $('#modelSelect').value=state.model || '';
 renderForecast();
}
function forecastRows() {
 const model=state.weather?.[state.range]?.[state.model]; if(!model) return [];
 const series=model.series || {}, daily=state.range==='daily';
 const key=daily?{temperature:'temperature_2m_max',rain:'precipitation_sum',wind:'wind_gusts_10m_max'}[state.metric]:{temperature:'temperature_2m',rain:'precipitation',wind:'wind_speed_10m'}[state.metric];
 return (series[key] || []).filter(([t])=>daily?t.slice(0,10)>=localDay():Date.parse(t)>=Date.now()-3600000).slice(0,daily?7:24).map(([t,v])=>({t,value:v==null?null:state.metric==='temperature'?convert(v):state.metric==='wind'?v*3.6:v,code:at(series,'weather_code',t),min:daily?convert(at(series,'temperature_2m_min',t)):null}));
}
function renderForecast() {
 const rows=forecastRows(), valid=rows.filter(r=>r.value!=null), daily=state.range==='daily';
 const suffix=state.metric==='temperature'?unit():state.metric==='rain'?'mm':'km/h';
 const model=state.weather?.[state.range]?.[state.model];
 $('#forecastInfo').textContent=model?`${modelNames[state.model] || state.model} · emisión ${time(model.issued_at,{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}`:'Sin previsión disponible';
 if(!valid.length) { $('#chart').innerHTML='<p class="empty">Este modelo no tiene datos para esta variable y periodo.</p>'; $('#hourStrip').innerHTML=''; return; }
 const lo=Math.min(...valid.map(r=>r.value)),hi=Math.max(...valid.map(r=>r.value));
 const bottom=state.metric==='temperature'?lo-3:0,top=state.metric==='temperature'?hi+3:Math.max(hi*1.2,1);
 const x=i=>36+i*610/Math.max(rows.length-1,1),y=v=>112-(v-bottom)/(top-bottom)*90;
 let path='',open=false;
 rows.forEach((r,i)=>{ if(r.value==null){open=false;return;} path+=`${open?'L':'M'}${x(i).toFixed(1)},${y(r.value).toFixed(1)} `;open=true; });
 const points=rows.map((r,i)=>r.value==null?'':`<circle class="chart-point" cx="${x(i)}" cy="${y(r.value)}" r="3" tabindex="0"><title>${esc(time(r.t,daily?{weekday:'short',day:'numeric'}:undefined))} · ${number(r.value,1)} ${suffix}</title></circle>`).join('');
 const grid=[0,.5,1].map(f=>{const v=bottom+(top-bottom)*f,yy=y(v); return `<line class="chart-grid" x1="36" y1="${yy}" x2="650" y2="${yy}"/><text class="chart-label" x="0" y="${yy+3}">${number(v)}</text>`;}).join('');
 const area=rows.every(r=>r.value!=null)?`<path d="${path} L${x(rows.length-1)},117 L36,117Z" fill="url(#chartFill)"/>`:'';
 $('#chart').innerHTML=`<svg viewBox="0 0 670 135" role="img" aria-label="Previsión de ${esc(state.metric==='temperature'?'temperatura':state.metric==='rain'?'lluvia':'viento')} en ${suffix}. Valores en Ver datos."><defs><linearGradient id="chartFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="currentColor" stop-opacity=".16"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient></defs>${grid}${area}<path class="chart-line" d="${path}"/>${points}</svg>`;
 const count=Math.min(rows.length,daily?7:8);
 const samples=Array.from({length:count},(_,i)=>rows[Math.round(i*(rows.length-1)/Math.max(count-1,1))]);
 $('#hourStrip').innerHTML=samples.map(r=>`<div class="hour-cell"><span>${esc(time(r.t,daily?{weekday:'short',day:'numeric'}:{hour:'2-digit',minute:'2-digit'}))}</span>${icon(weatherIcon(r.code))}<strong>${number(r.value,1)}${state.metric==='temperature'?'°':''}</strong></div>`).join('');
 $('#hourStrip').style.gridTemplateColumns=`repeat(${count},minmax(0,1fr))`;
}
function renderRisks() {
 const data=state.nearby;
 if(!data){$('#riskSummary').textContent='No se han podido consultar los avisos.';$('#riskList').innerHTML='<p class="empty">Estado desconocido. Reintenta la actualización.</p>';$('#navCount').textContent='—';return;}
 const items=data.items || [];
 $('#navCount').textContent=items.length;
 $('#riskSummary').textContent=items.length?`${items.length} incidencias recibidas en el radio de vigilancia.`:'Sin incidencias en la respuesta de las fuentes consultadas.';
 const unique=[...new Map(items.map(it=>[it.title,it])).values()];
 $('#riskList').innerHTML=unique.slice(0,2).map(it=>`<article class="risk-item"><span class="risk-icon ${['red','orange'].includes(it.level)?it.level:''}">${icon('alert')}</span><div><h3>${esc(it.title)}</h3><p>${esc(it.source)} · ${it.distance_km==null?'distancia no disponible':number(it.distance_km,1)+' km'} · ${esc(time(it.observed_at,{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}))}</p></div></article>`).join('') || '<p class="empty">Mantén tus fuentes actualizadas y consulta los avisos oficiales.</p>';
}
let controller;
async function load() {
 const generation=++state.generation; controller?.abort(); controller=new AbortController(); const signal=controller.signal;
 $('#refresh').disabled=true; $('#refresh').classList.add('spinning'); setConnection('Actualizando'); setNotice(''); state.envelopes=[]; state.error=false;
 try {
  const locations=await api('/locations',signal); if(generation!==state.generation)return;
  state.locations=locations.data || [];
  state.location=state.locations.find(l=>l.id===read('location',null)) || state.locations[0] || null;
  state.weather=null; state.nearby=null; resetWeather(); renderLocation();
  if(!state.location){setNotice('Añade tu primera ubicación desde el panel original. Después podrás seleccionarla aquí.');setConnection('Sin ubicaciones');renderRisks();return;}
  const q='?location_id='+encodeURIComponent(state.location.id);
  const results=await Promise.allSettled([api('/weather/summary'+q,signal),api('/nearby'+q+'&limit=20',signal)]);
  if(generation!==state.generation)return;
  results.forEach((result,i)=>{if(result.status==='fulfilled'){state.envelopes.push(result.value);if(i===0)state.weather=result.value.data;else state.nearby=result.value.data;}else state.error=true;});
  renderWeather();renderRisks();
  const stale=state.envelopes.some(e=>Object.values(e.meta?.freshness || {}).some(f=>f.stale));
  setConnection(state.error?'Datos parciales':stale?'Datos pendientes':document.querySelector('script[data-base]')?'Datos al día':'Servidor conectado',state.error || stale);
  if(state.error) setNotice('Algunas fuentes no han respondido. Los bloques sin datos muestran su estado; puedes reintentar con Actualizar.');
  else if(stale) setNotice('Hay fuentes con datos anteriores. Comprueba las fechas antes de interpretar la previsión.');
  const stamps=state.envelopes.map(e=>e.meta?.generated_at).filter(Boolean).sort();
  $('#updatedAt').textContent=stamps.length?`Consulta · ${time(stamps.at(-1),{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}`:'Sin fecha de actualización';
  const sources=[...new Set(state.envelopes.flatMap(e=>[...(e.meta?.sources || []),...(e.data?.sources || [])]))];
  const warnings=state.envelopes.flatMap(e=>e.meta?.warnings || []);
  const notices=state.envelopes.flatMap(e=>e.meta?.license_notices || []);
  $('#sourceDetails').textContent=`Fuentes: ${sources.join(', ') || 'no disponibles'}. ${warnings.length?'Avisos: '+warnings.map(w=>typeof w==='string'?w:JSON.stringify(w)).join(' · '):''} ${notices.length?'Licencias: '+notices.map(n=>typeof n==='string'?n:JSON.stringify(n)).join(' · '):'Meteorología: Open-Meteo (CC BY 4.0). Consulta la atribución de cada fuente en el panel original.'}`;
 } catch(error) {
  if(error.name==='AbortError' || generation!==state.generation)return;
  state.weather=null;state.nearby=null;resetWeather();renderRisks();setConnection('Sin conexión',true);setNotice('No se puede consultar el servidor. '+error.message);$('#updatedAt').textContent='No hay datos actuales';$('#sourceDetails').textContent='No se ha podido consultar el estado de las fuentes.';
 } finally { if(generation===state.generation){$('#refresh').disabled=false;$('#refresh').classList.remove('spinning');window.dispatchEvent(new Event('otea:data-ready'));} }
}
let checked=read('kit',[]); if(!Array.isArray(checked))checked=[];
function renderPrep() {
 const count=kit.filter(([id])=>checked.includes(id)).length,percentage=Math.round(count/kit.length*100);
 $('#prepRing').style.setProperty('--progress',percentage+'%');$('#prepPercent').innerHTML=`${percentage}<small>%</small>`;$('#prepCount').textContent=`${count} de ${kit.length} revisados`;
}
function locationList() {
 const q=$('#locationSearch').value.trim().toLocaleLowerCase('es');
 const locations=state.locations.filter(l=>[l.name,l.admin1].join(' ').toLocaleLowerCase('es').includes(q));
 $('#locationList').innerHTML=locations.map(l=>`<button class="location-option" data-location="${esc(l.id)}">${icon('pin')}<div><b>${esc(l.name)}</b><p>${esc(l.admin1 || l.country || '')}</p></div>${l.id===state.location?.id?icon('check'):''}</button>`).join('') || '<p class="empty">No hay ubicaciones guardadas que coincidan.</p>';
}
function showTable() {
 const rows=forecastRows(),suffix=state.metric==='temperature'?unit():state.metric==='rain'?'mm':'km/h';
 $('#tableTitle').textContent=`${state.metric==='temperature'?'Temperatura':state.metric==='rain'?'Precipitación':'Viento'} · ${state.range==='daily'?'7 días':'24 horas'}`;
 $('#tableContent').innerHTML=rows.length?`<table><thead><tr><th>Fecha y hora</th><th>${state.range==='daily'&&state.metric==='temperature'?'Máxima':'Valor'} (${suffix})</th>${state.range==='daily'&&state.metric==='temperature'?'<th>Mínima ('+suffix+')</th>':''}</tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(time(r.t,{weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}))}</td><td>${number(r.value,1)}</td>${state.range==='daily'&&state.metric==='temperature'?`<td>${number(r.min,1)}</td>`:''}</tr>`).join('')}</tbody></table>`:'<p class="empty">No hay datos para esta selección.</p>';
 $('#tableDialog').showModal();
}
window.addEventListener('otea:kit-change',()=>{checked=read('kit',[]);renderPrep();});
icons(); applyPrefs(); renderPrep(); renderLocation();
$('#refresh').addEventListener('click',load);
$('#themeButton').addEventListener('click',()=>{prefs.theme=prefs.theme==='dark'?'light':'dark';save('preferences',prefs);applyPrefs();});
$('#locationButton').addEventListener('click',()=>{$('#locationSearch').value='';locationList();$('#locationDialog').showModal();});
$('#locationSearch').addEventListener('input',locationList);
$('#locationList').addEventListener('click',e=>{const button=e.target.closest('[data-location]');if(!button)return;save('location',button.dataset.location);$('#locationDialog').close();load();});
$('#prepButton').addEventListener('click',()=>{location.hash='preparacion';});
$('#settingsButton').addEventListener('click',()=>$('#settingsDialog').showModal());
$('#mobileSettings').addEventListener('click',()=>$('#settingsDialog').showModal());
document.querySelectorAll('[data-close]').forEach(b=>b.addEventListener('click',()=>b.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom)d.close();}}));
$('#themeSelect').addEventListener('change',e=>{prefs.theme=e.target.value;save('preferences',prefs);applyPrefs();});
$('#unitsSettings').addEventListener('click',()=>$('#settingsDialog').close());
$('#motionToggle').addEventListener('change',e=>{prefs.motion=e.target.checked;save('preferences',prefs);applyPrefs();});
document.querySelectorAll('[data-range]').forEach(button=>button.addEventListener('click',()=>{state.range=button.dataset.range;document.querySelectorAll('[data-range]').forEach(b=>{b.classList.toggle('selected',b===button);b.setAttribute('aria-pressed',String(b===button));});renderWeather();}));
document.querySelectorAll('[data-metric]').forEach(button=>button.addEventListener('click',()=>{state.metric=button.dataset.metric;document.querySelectorAll('[data-metric]').forEach(b=>{b.classList.toggle('selected',b===button);b.setAttribute('aria-pressed',String(b===button));});renderForecast();}));
$('#modelSelect').addEventListener('change',e=>{state.model=e.target.value;renderForecast();});
$('#tableButton').addEventListener('click',showTable);
window.addEventListener('online',load);window.addEventListener('offline',()=>{setConnection('Sin conexión',true);setNotice('Sin conexión. Los datos visibles corresponden a la última consulta de esta sesión.');});
initializeWorkspace({state,reload:load,save,appearance:prefs,applyAppearance:applyPrefs,toast});
// El resumen es de lectura. La gestión conserva las acciones explícitas de la V1.
load();
// Los módulos detallados gestionan su propio refresco. No desmontar formularios
// de Ajustes ni la revisión personal mientras el usuario trabaja en ellos.
setInterval(()=>{if(!document.hidden && navigator.onLine && ['', '#panel', '#main'].includes(location.hash))load();},300000);

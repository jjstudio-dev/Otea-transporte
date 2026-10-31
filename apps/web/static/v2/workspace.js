// Se reutilizan los renderizadores y el registro de plugins del producto.
// La V2 mantiene su shell y sus estilos; no existe una lista reducida de widgets.
import { api, esc } from '../js/api.js';
import { renderWeatherDetails } from './weather-details.js';
import { renderRisks } from './risk-details.js';
import { renderPlace, renderTopicDirectory, renderEnvironmentTopic, renderPreparation, topicRoute } from './sections.js';
import { renderEvents } from '../js/pages/events.js';
import { renderHistory } from '../js/pages/history.js';
import { renderSettings } from '../js/pages/settings.js';
import { TOPIC_INFO } from '../js/pages/topic.js';
import { loadWebPlugins, availableTopics, TOPICS, stopWidgetTimers } from '../js/plugins.js';
import { disposeCharts } from '../js/charts.js';
import { loadPrefs, prefs as sharedPrefs } from '../js/prefs.js';
import { renderTabs } from '../js/ui.js';

export function initializeWorkspace({state, reload, save, appearance, applyAppearance, toast}) {
 const view=document.querySelector('#workspace');
 const titles={panel:['Un paso por delante.','El tiempo, lo importante cerca y tu preparación, de un vistazo.'],meteorologia:['Toda la previsión.','Tiempo actual, evolución por horas y comparación de modelos.'],lugar:['Tu lugar, al detalle.','Ficha del municipio, servicios y puntos de interés.'],riesgos:['Entender para anticiparse.','Avisos, eventos cercanos y seguimiento de riesgos.'],tema:['Un entorno. Muchas miradas.','Agua, mar, aire, montaña, cielo y actividad a tu alrededor.'],clima:['El tiempo deja huella.','Históricos, récords, comparación de años y evolución de las previsiones.'],ajustes:['Un observatorio a tu medida.','Ubicaciones, fuentes, addons y configuración de tu instancia.'],preparacion:['Prepararse es cuidarse.','Revisa tu equipo, tus contactos y tu plan personal.']};
 const aliases={main:'panel',forecast:'meteorologia',risks:'riesgos',historial:'clima',ficha:'lugar',eventos:'riesgos/mundo',fuentes:'ajustes/fuentes',preparedness:'preparacion','tema/tiempo':'meteorologia','tema/ciudad':'lugar','tema/riesgos':'riesgos'};
 let ready=false, running=false, requested=false;
 const app={locations:[],location:null};
 app.reloadLocations=async()=>{await reload();};
 app.addLocation=async(place)=>{
  const loc=(await api('/locations',{method:'POST',body:JSON.stringify({name:place.name,lat:place.lat,lon:place.lon,country:place.country,admin1:place.admin1,timezone:place.timezone || 'UTC'})})).data;
  save('location',loc.id);toast('Ubicación añadida. Las fuentes preparan sus datos en segundo plano.');await reload();
 };
 app.deleteLocation=async id=>{await api('/locations/'+encodeURIComponent(id),{method:'DELETE'});save('location',null);await reload();};
 window.dtTheme={get:()=>appearance.theme,set:mode=>{appearance.theme=mode==='auto'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):mode;save('preferences',appearance);applyAppearance();schedule();},next(){this.set(appearance.theme==='dark'?'light':'dark');return appearance.theme;}};

 function updateLinks(root) {
  root.querySelectorAll('a[href]').forEach(a=>{
   const raw=a.getAttribute('href');
   if(/^\/?(?:\.\.\/)?mapa\.html/.test(raw))a.setAttribute('href',raw.replace(/^\/?(?:\.\.\/)?mapa\.html/,'mapa.html'));
   if(/^\/?(?:\.\.\/)?emergencia\.html/.test(raw))a.setAttribute('href','emergencia.html');
  });
 }
 const observer=new MutationObserver(records=>{for(const record of records)for(const n of record.addedNodes)if(n.nodeType===1){updateLinks(n);if(n.matches('a[href]'))updateLinks(n.parentElement);}});
 observer.observe(view,{childList:true,subtree:true});

 async function render() {
  let route=location.hash.slice(1) || 'panel';
  if(aliases[route]){route=aliases[route];history.replaceState(null,'','#'+route);}
  let [page,sub]=route.split('/');if(!titles[page])page='panel';
  const overview=page==='panel';
  document.querySelector('.dashboard').hidden=!overview;
  document.querySelector('#workspaceSection').hidden=overview;
  document.querySelector('.page-heading h1').textContent=page==='tema'&&TOPICS[sub]?TOPICS[sub]:titles[page][0];
  document.querySelector('.page-heading .subtitle').textContent=page==='tema'&&TOPIC_INFO[sub]?TOPIC_INFO[sub]:titles[page][1];
  document.querySelector('.breadcrumb b').textContent=({panel:'Vista general',meteorologia:'Meteorología',lugar:'Lugar',riesgos:'Riesgos',tema:TOPICS[sub] || 'Temas',clima:'Clima',ajustes:'Ajustes',preparacion:'Mi preparación'})[page];
  document.querySelectorAll('.sidebar nav a[href^="#"]').forEach(a=>{const active=a.hash.split('/')[0]==='#'+page;a.classList.toggle('active',active);if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
  disposeCharts();stopWidgetTimers();document.querySelector('.menu-pop')?.remove();
  view.innerHTML='';
  const mount=document.createElement('div');
  view.appendChild(mount);
  mount.innerHTML='<div class="card"><p class="empty">Preparando tus datos…</p></div>';view.setAttribute('aria-busy','true');
  app.locations=state.locations;app.location=state.location;
  await loadPrefs();
  // Las unidades de los módulos y del resumen proceden de la misma preferencia.
  // Leerlas nunca escribe una configuración de servidor de forma implícita.
  if(appearance.unit!==sharedPrefs().display.temperature){appearance.unit=sharedPrefs().display.temperature;save('preferences',appearance);applyAppearance();}
  const reg=await loadWebPlugins();
  const topics=availableTopics(reg);
  document.querySelector('#topicRibbon').innerHTML=`<a href="#tema" ${page==='tema'&&!sub?'aria-current="page"':''}>Explorar temas</a>`+topics.filter(t=>!['tiempo','ciudad','riesgos'].includes(t)).map(t=>`<a href="${topicRoute(t)}" ${page==='tema'&&sub===t?'aria-current="page"':''} title="${esc(TOPIC_INFO[t])}">${esc(TOPICS[t])}</a>`).join('');
  document.querySelector('#topicRibbon').hidden=page!=='tema';
  try {
   if(page==='panel')mount.innerHTML='';
   else if(page==='meteorologia')await renderWeatherDetails(mount,app);
   else if(page==='lugar')await renderPlace(mount,app);
   else if(page==='riesgos')await renderTabs(mount,app,'riesgos',[{id:'cerca',label:'Cerca de mí',icon:'lugar',render:renderRisks},{id:'mundo',label:'España y mundo',icon:'mapa',render:renderEvents}],sub);
   else if(page==='tema'){if(TOPICS[sub])await renderEnvironmentTopic(mount,app,sub);else renderTopicDirectory(mount,reg);}
   else if(page==='preparacion')renderPreparation(mount,save);
   else if(page==='clima')await renderHistory(mount,app);
   else if(page==='ajustes')await renderSettings(mount,app,sub);
   updateLinks(view);
  }catch(error){view.innerHTML=`<div class="card"><h2>No se pudo cargar esta sección</h2><p class="err">${esc(error.message)}</p><button id="workspaceRetry">Reintentar</button></div>`;view.querySelector('#workspaceRetry').addEventListener('click',schedule);}
  finally{view.removeAttribute('aria-busy');window.dispatchEvent(new CustomEvent('otea:route-ready',{detail:{page,sub}}));}
 }
 // Algunos renderizadores existentes usan IDs globales después de esperar a la API.
 // Serializar los cambios evita desmontarlos mientras todavía están pintando.
 async function schedule() {
  if(!ready)return;requested=true;if(running)return;running=true;
  try{while(requested){requested=false;await render();}}finally{running=false;}
 }
 window.addEventListener('otea:data-ready',()=>{ready=true;schedule();});
 window.addEventListener('hashchange',()=>{schedule();window.scrollTo({top:0,behavior:'instant'});});
 window.addEventListener('otea:appearance',()=>{if(ready)schedule();});

 // Búsqueda global: usa la misma geocodificación y alta de ubicaciones que la V1.
 const search=document.querySelector('#addPlaceSearch'),results=document.querySelector('#addPlaceResults');
 let timer,searchVersion=0;
 search.addEventListener('input',()=>{
  clearTimeout(timer);const version=++searchVersion,q=search.value.trim();results.innerHTML='';if(q.length<2)return;
  timer=setTimeout(async()=>{
   results.textContent='Buscando lugares…';
   try{const places=(await api('/geocode?q='+encodeURIComponent(q))).data;if(version!==searchVersion)return;
    results.innerHTML=places.map((p,i)=>`<button class="location-option" data-place="${i}"><div><b>${esc(p.name)}</b><p>${esc([p.admin1,p.country].filter(Boolean).join(', '))}</p></div><span>+</span></button>`).join('') || '<p class="empty">Sin resultados.</p>';
    results.querySelectorAll('[data-place]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;try{await app.addLocation(places[+b.dataset.place]);document.querySelector('#locationDialog').close();search.value='';results.innerHTML='';}catch(e){toast(e.message);b.disabled=false;}}));
   }catch(e){if(version===searchVersion)results.textContent=e.message;}
  },300);
 });
 document.querySelector('#managePlaces').addEventListener('click',()=>document.querySelector('#locationDialog').close());
}

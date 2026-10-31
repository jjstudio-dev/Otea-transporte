import { esc } from '../js/api.js';
import { renderWidgets, widgetsOfTopic, availableTopics, TOPICS, icon } from '../js/plugins.js';
import { TOPIC_INFO } from '../js/pages/topic.js';

// Cada categoría tiene un destino único. Los enlaces antiguos siguen llevándote allí.
export const topicRoute=t=>({tiempo:'#meteorologia',ciudad:'#lugar',riesgos:'#riesgos'}[t] || '#tema/'+t);

export function renderTopicDirectory(view,registry) {
 const topics=availableTopics(registry);
 view.innerHTML=`<div class="section-directory">${topics.map(t=>`<a class="section-link" data-cat="${t}" href="${topicRoute(t)}"><span class="badge-ico">${icon(t)}</span><div><h2>${esc(TOPICS[t])}</h2><p>${esc(TOPIC_INFO[t])}</p></div><span aria-hidden="true">↗</span></a>`).join('')}</div>`;
}

export async function renderPlace(view,app) {
 const loc=app.location;
 if(!loc){view.innerHTML='<div class="card empty">Selecciona o añade una ubicación para ver su ficha.</div>';return;}
 view.innerHTML=`<div class="grid"><section class="card place-intro"><div><p class="eyebrow">TU UBICACIÓN</p><h2>${esc(loc.name)}</h2><p class="muted">${esc([loc.admin1,loc.country].filter(Boolean).join(' · '))}</p></div><dl class="kv"><dt>Coordenadas</dt><dd>${loc.lat.toFixed(4)}, ${loc.lon.toFixed(4)}</dd><dt>Altitud del modelo</dt><dd>${loc.elevation_m==null?'—':Math.round(loc.elevation_m)+' m'}</dd><dt>Zona horaria</dt><dd>${esc(loc.timezone)}</dd><dt>Radio de vigilancia</dt><dd>${loc.watch_radius_km} km</dd></dl><div class="row"><a class="button" href="mapa.html#${loc.lat},${loc.lon},12;v=2d">Explorar el mapa ↗</a><a class="button" href="#ajustes/ubicaciones">Gestionar ubicación</a></div></section><div id="placeWidgets" style="display:contents"></div></div>`;
 await renderWidgets(view.querySelector('#placeWidgets'),'tema-ciudad',{location:loc,app},widgetsOfTopic);
}

export async function renderEnvironmentTopic(view,app,topic) {
 const loc=app.location;
 view.innerHTML=`<div class="grid"><div id="environmentWidgets" style="display:contents"></div></div>`;
 const n=await renderWidgets(view.querySelector('#environmentWidgets'),`tema-${topic}`,{location:loc,app},widgetsOfTopic);
 if(!n)view.innerHTML=`<section class="card empty">No hay módulos de ${esc(TOPICS[topic] || topic)} activos para esta ubicación. <a href="#ajustes/addons">Revisar addons y cobertura</a></section>`;
}

export const PREPARATION_ITEMS=[['water','Agua y alimentos','Revisa las reservas y sus fechas de consumo.'],['light','Luz y energía','Comprueba la linterna, las pilas y la batería externa.'],['health','Botiquín y medicación','Revisa el material y las necesidades personales.'],['radio','Información y comunicación','Ten disponibles la radio y los contactos importantes.'],['documents','Documentación','Comprueba que tus copias y teléfonos estén accesibles.'],['plan','Plan de encuentro','Acuerda un punto de reunión con tu entorno.']];
const KIT=PREPARATION_ITEMS;

export function renderPreparation(view,save) {
 let checked=[];try{checked=JSON.parse(localStorage.getItem('otea.v2.kit')) || [];}catch{}
 if(!Array.isArray(checked))checked=[];
 view.innerHTML=`<div class="preparation-layout"><section class="card"><div class="card-h"><span class="badge-ico">${icon('riesgos')}</span><h2>Tu revisión personal</h2><span class="pill" id="reviewCount"></span></div><p class="muted">Marca cada apartado cuando lo hayas revisado. Tu progreso se guarda en este navegador.</p><div class="checklist">${KIT.map(([id,title,detail])=>`<label class="check-item"><input type="checkbox" data-review="${id}" ${checked.includes(id)?'checked':''}><span><b>${title}</b><span>${detail}</span></span></label>`).join('')}</div><p class="attr">Es una lista de revisión personal, no una evaluación de seguridad.</p></section><aside class="preparation-aside"><section class="card emergency-entry"><p class="eyebrow">CUANDO LO NECESITAS</p><h2>Lo esencial,<br>siempre cerca.</h2><p>Accede a los avisos, teléfonos, servicios cercanos y al inventario completo de emergencia.</p><a class="primary-button" href="emergencia.html">Abrir modo emergencia <span>↗</span></a><p class="attr">Ábrelo con conexión para guardar la información disponible en este dispositivo.</p></section><section class="card"><h2>Conoce tu entorno</h2><div class="preparation-links"><a href="#riesgos">Revisar los riesgos cercanos <span>→</span></a><a href="#lugar">Consultar servicios de tu ubicación <span>→</span></a><a href="mapa.html">Explorar accesos y territorio <span>↗</span></a></div></section></aside></div>`;
 const count=()=>view.querySelector('#reviewCount').textContent=`${checked.filter(id=>KIT.some(k=>k[0]===id)).length} de ${KIT.length} revisados`;
 view.querySelectorAll('[data-review]').forEach(input=>input.addEventListener('change',()=>{checked=[...view.querySelectorAll('[data-review]:checked')].map(i=>i.dataset.review);save('kit',checked);count();window.dispatchEvent(new Event('otea:kit-change'));}));
 count();
}

// Páginas de tema (#tema/<id>, plan paso 5): todo lo de un tema en un sitio. Las genera el shell a partir de la
// `category` de los widgets: un addon nuevo aparece solo en su tema.
import { api, esc, qs } from "../api.js";
import { card as nearCard } from "../nearby.js";
import { availableTopics, loadWebPlugins, renderWidgets, TOPICS, widgetsOfTopic } from "../plugins.js";
import { icon } from "../ui.js";

export const TOPIC_INFO = {
  tiempo: "Previsión, modelos y observación",
  agua: "Ríos, ramblas, embalses y lluvia en tiempo real",
  mar: "Oleaje, mareas, corrientes y temperatura del agua",
  montana: "Nieve, estaciones de esquí y montaña",
  cielo: "Sol, Luna, satélites y clima espacial",
  aire: "Calidad del aire, polvo, UV y polen",
  riesgos: "Avisos oficiales, ciclones y otros fenómenos",
  trafico: "Aviación y tráfico",
  ciudad: "Datos del municipio y servicios cercanos",
  energia: "Electricidad: demanda, precios y renovables",
  camaras: "Cámaras en directo",
};

export async function renderTopic(view, app, topic) {
  const reg = await loadWebPlugins();
  const topics = availableTopics(reg);
  if (!TOPICS[topic] || !topics.includes(topic)) {
    view.innerHTML = `<div class="grid"><div class="card">${topics.length ? `<h2>Temas</h2><div class="topic-list">${topics.map((t) =>
      `<a class="topic-link" data-cat="${t}" href="#tema/${t}"><span class="badge-ico">${icon(t)}</span><span><b>${esc(TOPICS[t])}</b>
        <small class="muted">${esc(TOPIC_INFO[t] || "")}</small></span></a>`).join("")}</div>`
      : `<div class="empty">Ningún addon instalado aporta temas todavía.</div>`}</div></div>`;
    return;
  }
  const loc = app.location;
  view.innerHTML = `<div class="grid">
    <div class="card topic-head" data-cat="${topic}"><span class="badge-ico lg">${icon(topic, "i lg")}</span>
      <div><h1>${esc(TOPICS[topic])}</h1><div class="muted">${esc(TOPIC_INFO[topic] || "")}${loc ? ` · ${esc(loc.name)}` : ""}</div></div></div>
    <div id="topicNear" style="display:contents"></div>
    <div id="topicWidgets" style="display:contents"></div>
  </div>`;
  const near = loc ? api(`/nearby${qs({ location_id: loc.id, min_level: "yellow" })}`).then(({ data }) => {
    const mine = data.items.filter((it) => it.family === topic);
    if (mine.length) {
      view.querySelector("#topicNear").innerHTML = `<div class="card"><h2>Cerca de ${esc(loc.name)}</h2>
        <div class="near-grid">${mine.map((it) => nearCard(it)).join("")}</div></div>`;
    }
  }).catch(() => {}) : null;
  await Promise.all([near, renderWidgets(view.querySelector("#topicWidgets"), `tema-${topic}`, { location: loc, app },
                                         widgetsOfTopic)]);
}

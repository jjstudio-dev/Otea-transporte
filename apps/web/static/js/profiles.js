// Perfiles de uso del mapa: con un clic dejan encendido solo lo que le interesa a quien mira (tiempo, trenes, aviación…).
// Un perfil es un dato: `layers` (capas raster) y `overlays` (capas de los plugins y del core) que quedan encendidas; todo
// lo demás, salvo el mapa base, se apaga. Un id que no existe (addon apagado) se ignora. `quick` son los botones de la
// barra rápida (ids de overlay o capa) y `view`, si la hay, centra el mapa ({ lat, lon, zoom }).
export const BUILTIN_PROFILES = [
  { id: "mia", label: "Mi selección", note: "Lo que tú dejaste encendido a mano.", keep: true },
  { id: "tiempo", label: "Tiempo", note: "Radar, nubes, rayos, viento y avisos. Sin tráfico ni radio.",
    layers: ["rainviewer.radar", "eumetview.geocolour", "eumetview.lightning"],
    overlays: ["locations", "regions", "modelos.flechas", "meteoalarm.zones", "nhc.storms"],
    quick: ["rainviewer.radar", "eumetview.lightning", "eumetview.geocolour", "modelos.flechas", "meteoalarm.zones"] },
  { id: "trenes", label: "Trenes", note: "Trenes de Renfe en vivo, sin nubes ni tiempo.",
    layers: [], overlays: ["locations", "trenes.trains"], quick: ["trenes.trains"] },
  { id: "aviacion", label: "Aviación", note: "Aviones en vivo, aeropuertos con su METAR y seguridad aérea.",
    layers: [], overlays: ["locations", "adsb-lol.aircraft", "opensky.aircraft", "aeropuertos.metar", "air-watch.security"],
    quick: ["adsb-lol.aircraft", "opensky.aircraft", "aeropuertos.metar", "air-watch.security"] },
  { id: "barcos", label: "Barcos", note: "Barcos en vivo (AIS), boyas y oleaje.",
    layers: [], overlays: ["locations", "ais.barcos", "mar.oleaje", "ndbc.boyas"], quick: ["ais.barcos", "mar.oleaje", "ndbc.boyas"] },
  { id: "urbano", label: "Ciudad", note: "Bicis compartidas y trenes de Cercanías.",
    layers: [], overlays: ["locations", "bicis.estaciones", "trenes.trains"], quick: ["bicis.estaciones", "trenes.trains"] },
  { id: "mar", label: "Mar", note: "Oleaje, corrientes, boyas y nivel del mar.",
    layers: ["gibs.sst"], overlays: ["locations", "mar.oleaje", "mar.corrientes", "ndbc.boyas", "emodnet-physics.mareografos"],
    quick: ["mar.oleaje", "mar.corrientes", "ndbc.boyas"] },
  { id: "radio", label: "Radio", note: "Nodos MeshCore y emisores de FM.",
    layers: [], overlays: ["locations", "meshcore.nodos", "fm-emisores.emisores"], quick: ["meshcore.nodos", "fm-emisores.emisores"] },
  { id: "riesgos", label: "Riesgos", note: "Terremotos, incendios, ciclones y avisos oficiales.",
    layers: ["eumetview.fire_power"], overlays: ["locations", "regions", "quakes", "events", "meteoalarm.zones", "nhc.storms"],
    quick: ["quakes", "events", "meteoalarm.zones"] },
];

// Qué ve cada edición en el mapa: perfiles ofrecidos (en este orden), el de arranque y la barra rápida (ids de capa u
// overlay). Sin edición (instalación completa) no se filtra nada. `static.json` puede traer `edition.map` y lo prima.
export const EDITION_MAP = {
  tiempo: { profiles: ["tiempo", "mia"], start: "tiempo",
    quick: ["rainviewer.radar", "eumetview.lightning", "eumetview.geocolour", "modelos.flechas", "mar.oleaje", "meteoalarm.zones"] },
  alertas: { profiles: ["riesgos", "tiempo", "mia"], start: "riesgos",
    quick: ["meteoalarm.zones", "quakes", "events", "nhc.storms", "eumetview.fire_power", "eumetview.lightning"] },
  transporte: { profiles: ["trenes", "aviacion", "barcos", "urbano", "mia"], start: "trenes",
    quick: ["trenes.trains", "adsb-lol.aircraft", "opensky.aircraft", "aeropuertos.metar", "ais.barcos", "bicis.estaciones",
            "air-watch.security", "celestrak.sats", "events"] },
};

/** Perfiles integrados más los que aportan los plugins (`definePlugin({ profiles })`); gana el último con el mismo id. */
export function allProfiles(registry) {
  const byId = new Map(BUILTIN_PROFILES.map((p) => [p.id, p]));
  for (const pl of registry.plugins || []) for (const p of pl.def.profiles || []) byId.set(p.id, { ...p, plugin: pl.id });
  return [...byId.values()];
}

/** ¿Tiene el perfil algo que mostrar con las capas y overlays que existen? (si no, su botón no sale) */
export function usable(p, layerIds, overlayIds) {
  return p.keep || [...(p.layers || [])].some((id) => layerIds.has(id)) || [...(p.overlays || [])]
    .some((id) => overlayIds.has(id) && id !== "locations" && id !== "regions");
}

/** El perfil activo según lo encendido, o null si se tocó algo a mano. `on` y `ov` son los mapas de estado de `S`. */
export function matching(profiles, layerIds, overlayIds, on, ov, baseIds) {
  const onSet = new Set([...layerIds].filter((id) => on[id] && !baseIds.has(id)));
  const ovSet = new Set([...overlayIds].filter((id) => ov[id]));
  return profiles.find((p) => {
    if (p.keep) return false;
    const wantL = (p.layers || []).filter((id) => layerIds.has(id)), wantO = (p.overlays || []).filter((id) => overlayIds.has(id));
    return wantL.length === onSet.size && wantL.every((id) => onSet.has(id)) && wantO.length === ovSet.size && wantO.every((id) => ovSet.has(id));
  })?.id || null;
}

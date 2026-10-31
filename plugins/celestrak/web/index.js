// Parte web de celestrak (webApi 1): satélites propagados en el navegador con SGP4 (satellite.js del vendor).
import { definePlugin } from "/js/plugins.js";

const GROUPS = ["stations", "visual"];
const TLE_TTL_MS = 6 * 3600 * 1000;   // CelesTrak pide no repetir un grupo más de una vez cada 2 h
let cache = { at: 0, recs: [] };

async function satrecs(api, qs, satellite) {
  if (Date.now() - cache.at < TLE_TTL_MS && cache.recs.length) return cache.recs;
  const groups = await Promise.all(GROUPS.map((g) => api(`/x/celestrak/gp${qs({ group: g })}`)));
  const seen = new Set();
  cache = {
    at: Date.now(),
    recs: groups.flatMap((g) => g.data).filter((s) => !seen.has(s.norad) && seen.add(s.norad))
      .map((s) => ({ ...s, rec: satellite.twoline2satrec(s.line1, s.line2) })),
  };
  return cache.recs;
}

/** Antigüedad (días) de los elementos orbitales: la época del TLE frente a ahora. */
function tleAgeDays(rec) {
  const yr = rec.epochyr < 57 ? 2000 + rec.epochyr : 1900 + rec.epochyr;
  return (Date.now() - (Date.UTC(yr, 0, 1) + (rec.epochdays - 1) * 86400e3)) / 86400e3;
}

function propagate(recs, satellite) {
  const now = new Date(), gmst = satellite.gstime(now);
  return recs.map((s) => {
    const pv = satellite.propagate(s.rec, now);
    if (!pv.position) return null;
    const g = satellite.eciToGeodetic(pv.position, gmst);
    return { name: s.name, norad: s.norad, lat: satellite.degreesLat(g.latitude), lon: satellite.degreesLong(g.longitude),
             alt_km: g.height, rec: s.rec, tle_days: tleAgeDays(s.rec) };
  }).filter(Boolean);
}

/** Una vuelta completa desde ahora (periodo = 2π / movimiento medio), con la longitud continua para no cruzar el mapa. */
function orbit(rec, satellite) {
  const period = (2 * Math.PI) / rec.no, t0 = Date.now(), pts = [];   // rec.no en rad/min
  for (let min = 0; min <= period; min += 0.5) {
    const t = new Date(t0 + min * 60000), pv = satellite.propagate(rec, t);
    if (!pv.position) continue;
    const g = satellite.eciToGeodetic(pv.position, satellite.gstime(t));
    let lon = satellite.degreesLong(g.longitude);
    const prev = pts.at(-1)?.lon;
    if (prev != null) lon += Math.round((prev - lon) / 360) * 360;
    pts.push({ lon, lat: satellite.degreesLat(g.latitude), alt_m: g.height * 1000 });
  }
  return { period, pts };
}

export default definePlugin({
  id: "celestrak",
  webApi: 1,
  overlays: [{
    id: "sats",
    label: "Satélites (estaciones y visibles)",
    defaultOn: false,
    refreshMs: 3000,   // solo se vuelve a propagar: los elementos orbitales se guardan 6 h
    attribution: "CelesTrak",
    async load({ api, qs, satellite }) {
      if (!satellite) throw new Error("satellite.js no está cargado");
      return propagate(await satrecs(api, qs, satellite), satellite);
    },
    mark: (s) => ({ id: s.norad, lon: s.lon, lat: s.lat, alt_m: s.alt_km * 1000, color: "#f2c94c", size: 6, label: s.name }),
    pick(s, { esc, ui, satellite }) {
      const o = s.rec && satellite ? orbit(s.rec, satellite) : null;
      if (o) ui.drawTrail(o.pts);      // la vuelta que va a dar, a su altura real
      ui.show(`<b>${esc(s.name)}</b><dl class="kv"><dt>NORAD</dt><dd>${s.norad}</dd>
        <dt>Altitud</dt><dd>${Math.round(s.alt_km)} km</dd><dt>Posición</dt><dd>${s.lat.toFixed(2)}, ${s.lon.toFixed(2)}</dd>
        ${o ? `<dt>Una vuelta</dt><dd>${Math.round(o.period)} min</dd>` : ""}
        <dt>Elementos orbitales</dt><dd>de hace ${s.tle_days < 1 ? "menos de 1 día" : Math.round(s.tle_days) + " días"}${s.tle_days > 7 ? " (la posición pierde precisión)" : ""}</dd></dl>
        <small>Posición calculada (no medida), propagada en tu navegador (SGP4) con elementos de CelesTrak${o ? "; en amarillo, su próxima órbita" : ""}</small>`);
    },
    status: (items) => `${items.length} satélites`,
  }],
});

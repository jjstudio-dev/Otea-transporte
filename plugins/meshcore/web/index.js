// Parte web de meshcore (webApi 1): nodos de la red MeshCore en España como capa del mapa (completa en local, limitada en Pages).
import { definePlugin } from "/js/plugins.js";

const KIND = {
  repeater: { label: "Repetidor", color: "#0f766e", size: 7 },
  room: { label: "Sala", color: "#7c3aed", size: 7 },
  sensor: { label: "Sensor", color: "#b45309", size: 6 },
  client: { label: "Cliente", color: "#64748b", size: 4 },
  unknown: { label: "Nodo", color: "#64748b", size: 4 },
};
const NOTE = "Datos del mapa de MeshCore (map.meshcore.io), subidos por sus usuarios.";
const day = (iso) => (iso ? iso.slice(0, 10) : "–");
const OLD_MS = 90 * 86400000;

export default definePlugin({
  id: "meshcore",
  webApi: 1,
  overlays: [{
    id: "nodos",
    label: "MeshCore · nodos de la red",
    defaultOn: false,
    refreshMs: 6 * 3600000,
    attribution: () => "MeshCore · map.meshcore.io",
    load: async (ctx) => {
      try {
        const r = await ctx.api("/x/meshcore/nodos");
        if (r.meta.layer_enabled === false) return Object.assign([], { hidden: true });
        return Object.assign(r.data, { edition: r.meta.edition, counts: r.meta.counts });
      } catch (e) {
        ctx.toast?.("No se pudo cargar los nodos de MeshCore.");
        return [];
      }
    },
    mark: (n) => {
      const k = KIND[n.kind] || KIND.unknown;
      const stale = n.last_advert && Date.now() - Date.parse(n.last_advert) > OLD_MS;
      return { id: n.id, lon: n.lon, lat: n.lat, alt_m: 0, color: stale ? "#94a3b8" : k.color, size: k.size,
        label: n.kind === "client" ? undefined : n.name || undefined, labelMaxDistance: 3e4 };
    },
    pick: (n, ctx) => {
      const k = KIND[n.kind] || KIND.unknown;
      const r = n.radio || {};
      const radio = r.freq_mhz ? `<br><small>${r.freq_mhz} MHz · SF${r.sf ?? "?"} · BW ${r.bw_khz ?? "?"} kHz · CR ${r.cr ?? "?"}</small>` : "";
      ctx.ui.show(`<b>${ctx.esc(n.name || "(sin nombre)")}</b> <small>${k.label}</small><br>
        Último aviso: ${day(n.last_advert)}${radio}<br><small>${NOTE}</small>`);
    },
    status: (items) => {
      if (items.hidden) return "oculta en Ajustes → Addons → MeshCore";
      const c = items.counts || {};
      const parts = [["repeater", "repetidores"], ["room", "salas"], ["sensor", "sensores"], ["client", "clientes"]]
        .filter(([k]) => c[k]).map(([k, l]) => `${c[k]} ${l}`);
      return `${items.length} nodos${parts.length ? ` (${parts.join(", ")})` : ""}${items.edition === "limited" ? " · edición limitada" : ""}`;
    },
  }],
});

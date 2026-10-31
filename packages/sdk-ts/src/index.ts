// Cliente de Otea (antes Dash Tiempo) para tus apps. Los tipos salen de docs/api/openapi.v1.json:
//   npm run generate   (tras `python tasks.py openapi` en el servidor)
import createFetchClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type { components, paths } from "./schema";

/** Cuerpos de /v1 tipados desde el OpenAPI. */
type S = components["schemas"];
export type Location = S["Location"];
export type WeatherCurrent = S["WeatherCurrent"];
export type WeatherForecast = S["WeatherForecast"];
export type EventCollection = S["EventCollection"];
export type EventNear = S["EventNear"];
export type Alerts = S["Alerts"];
export type AlertRow = S["AlertRow"];
export type Layer = S["Layer"];
export type PluginInfo = S["PluginInfo"];
export type ApiError = S["ErrorBody"];

export interface DashTiempoOptions {
  /** p. ej. "http://100.64.0.5:8000" (VPN) o "http://192.168.1.10:8080" (Caddy en la LAN) */
  baseUrl: string;
  /** Token de `dash-tiempo apikey create` (dt_…) */
  apiKey: string;
  fetch?: typeof fetch;
}

export interface Envelope<T> {
  data: T;
  meta: {
    generated_at: string;
    sources: string[];
    freshness: Record<string, { ingested_at: string | null; stale: boolean; status?: string; age_s?: number }>;
    license_notices: { source: string; license: string; text: string; url?: string | null }[];
    connectivity: "online" | "degraded" | "offline";
    warnings: string[];
    [key: string]: unknown;
  };
}

export class DashTiempoError extends Error {
  constructor(public status: number, public code: string, message: string, public details: unknown = {}) {
    super(message);
  }
}

export function createDashTiempoClient(opts: DashTiempoOptions) {
  const base = opts.baseUrl.replace(/\/$/, "");
  const raw = createFetchClient<paths>({
    baseUrl: base,
    headers: { Authorization: `Bearer ${opts.apiKey}` },
    fetch: opts.fetch,
  });

  async function get<T>(path: string, query: Record<string, string | number | boolean | undefined> = {}) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== "") qs.set(k, String(v));
    const resp = await (opts.fetch ?? fetch)(`${base}${path}${qs.size ? "?" + qs : ""}`, {
      headers: { Authorization: `Bearer ${opts.apiKey}` },
    });
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const e = body?.error ?? {};
      throw new DashTiempoError(resp.status, e.code ?? "HTTP", e.message ?? resp.statusText, e.details);
    }
    return body as Envelope<T>;
  }

  const app = "/v1/x/app-api";
  return {
    /** Cliente tipado completo sobre /v1 (rutas genéricas). */
    raw,
    catalog: () => get<Record<string, unknown>>(`${app}/catalog`),
    summary: (locationId: string, model?: string) =>
      get<Record<string, unknown>>(`${app}/summary`, { location_id: locationId, model }),

    /** Recorre el historial por bloques (cursor) y devuelve cada bloque. */
    async *history(locationId: string, variables: string[], q: { from?: string; to?: string; agg?: string;
                                                                   stat?: string; limit?: number } = {}) {
      let cursor: string | undefined;
      do {
        const page = await get<{ series: Record<string, [string, number | null][]>; cursor: string | null;
                                 has_more: boolean }>(`${app}/history`,
          { location_id: locationId, variables: variables.join(","), ...q, cursor });
        yield page.data.series;
        cursor = page.data.has_more ? page.data.cursor ?? undefined : undefined;
      } while (cursor);
    },

    /**
     * Sincronización incremental: guarda `cursor` en tu app y pásalo la próxima vez.
     * Devuelve todos los cambios pendientes y el cursor nuevo.
     */
    async sync(datasets: ("events" | "series" | "observations" | "alerts")[], cursor?: string, locationId?: string) {
      const out: Record<string, unknown[]> = {};
      let more = true;
      while (more) {
        const page = await get<Record<string, unknown>>(`${app}/sync`,
          { datasets: datasets.join(","), cursor, location_id: locationId });
        for (const ds of datasets) (out[ds] ??= []).push(...((page.data[ds] as unknown[]) ?? []));
        cursor = page.data.cursor as string;
        more = Boolean(page.data.has_more);
      }
      return { changes: out, cursor };
    },

    exportUrl: (q: Record<string, string>) => `${base}${app}/export?${new URLSearchParams(q)}`,

    /** Push en vivo. En el navegador la key va en el subprotocolo (los WebSocket no admiten cabeceras). */
    stream(topics: string[], onMessage: (msg: { type: string; topic?: string; data?: unknown }) => void) {
      const url = `${base.replace(/^http/, "ws")}${app}/stream?topics=${topics.join(",")}`;
      const ws = new WebSocket(url, ["dt.v1", `dt.token.${opts.apiKey}`]);
      ws.onmessage = (ev) => onMessage(JSON.parse(String(ev.data)));
      return ws;
    },
  };
}

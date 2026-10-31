# API para tus apps: addon `app-api`

Sirve a tus apps personales (móvil, escritorio, scripts) los datos y el historial que recoge Otea.
- Es un **addon de servicio**: va en el mismo proceso, **solo lee** el almacén y usa únicamente `dash_core.sdk`.
- Tiene versionado propio (`app_api_version`, hoy **1.0**). Un cambio incompatible irá en `/v1/x/app-api/v2/…`, manteniendo la versión anterior.

## Acceso

Crea una key con los scopes justos (`dash-tiempo apikey create --help`):

```bash
dash-tiempo apikey create movil -s read:weather -s read:history -s read:* -s stream
```

Envíala como `Authorization: Bearer dt_…`. En un WebSocket desde el navegador, usa el subprotocolo `dt.token.<token>` junto a `dt.v1`.

## Rutas (`/v1/x/app-api`)

| Ruta | Scope | Qué devuelve |
|---|---|---|
| `GET /catalog` | `read:weather` | Ubicaciones con sus variables y modelos, series, tipos de evento, fuentes (con frescura) y plugins con su atribución |
| `GET /summary?location_id=&model=` | `read:weather` | Respuesta compacta para el móvil:<br>· `now`<br>· `hourly`: próximas 48 h del mejor modelo<br>· `daily`: 7 días por modelo<br>· `air`: CAMS<br>· `events`: últimos 3 días en el radio de la ubicación<br>· `kp` |
| `GET /history?location_id=&variables=a,b&from=&to=&agg=&stat=&limit=&cursor=` | `read:history` | Hasta 20 variables en una llamada, por bloques de `limit` puntos. `cursor` lleva al bloque siguiente (`has_more`) |
| `GET /sync?datasets=events,series,observations&location_id=&cursor=&limit=` | `read:*` | Cambios incrementales para tu caché local (ver abajo) |
| `GET /export?dataset=observations\|events\|series&format=csv\|json\|geojson&from=&to=&location_id=&variables=&series_key=&types=` | `export` | Descarga en streaming. `json` es NDJSON (un objeto por línea) y `geojson` solo vale para eventos |
| `WS /stream?topics=events,tracks,series,ingest,connectivity` | `stream` | Push en vivo desde el bus: `hello`, después `{type: "event", topic, data}` y un `ping` cada 25 s |

Todas las respuestas HTTP usan el envelope (`data` y `meta`):
- `meta.freshness`: frescura real de cada fuente;
- `meta.license_notices`;
- `meta.connectivity`;
- `meta.warnings`.

Los errores usan `{error: {code, message, details, trace_id}}`.

## Sincronizar sin perder ni repetir datos

1. La primera llamada va sin `cursor` y devuelve todo desde el principio, en páginas de `limit`.
2. Mientras `has_more` sea `true`, repite la llamada con el `cursor` devuelto.
3. **Guarda el último `cursor`.** La próxima vez solo llegará lo nuevo o lo que haya cambiado (por ejemplo, un terremoto con la magnitud revisada).

El cursor es opaco y lleva la ubicación si pides `observations`. Las marcas de cambio tienen microsegundos y crecen siempre: un cambio en el mismo segundo que el cursor no se pierde.

## Clientes

- **TypeScript:** `packages/sdk-ts`, con tipos generados desde `docs/api/openapi.v1.json` (`npm run generate`). Incluye `createDashTiempoClient({ baseUrl, apiKey })`, con `summary`, `history` (generador por bloques), `sync`, `exportUrl` y `stream`.
- **Python:** `packages/sdk-python` (`pip install ./packages/sdk-python`). Incluye `DashTiempo(base_url, key)`, con `summary`, `history`, `sync`, `export` (streaming) y `stream` (extra `stream`).

```python
from dash_tiempo_client import DashTiempo
dt = DashTiempo("http://100.64.0.5:8000", "dt_…")
cambios, cursor = dt.sync(["events", "series"], cursor=cursor_guardado)
```

## Licencias

El uso es personal. Para keys con el scope `client:shared` (clientes compartidos), el addon **filtra** las fuentes cuyo plugin declara `license_policies: [no-redistribution]`. Así se cumple el 

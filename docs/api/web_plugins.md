# Plugins web en tiempo de ejecución: contrato `webApi 1`

Un plugin aporta widgets al Panel y capas al mapa sin tocar la web y sin compilar nada.

## 1. Declararlo

En `plugin.yaml`:

```yaml
web: { entry: web/index.js }
```

El core sirve **solo** `plugins/<dir>/web/**` en `/v1/plugins/<id>/web/…`:
- Solo `.js`, `.mjs`, `.css`, `.json`, `.svg`, `.png`, `.webp` y `.woff2`.
- No se puede salir de `web/`.
- Es una ruta pública: no pongas secretos en la parte web.

`/v1/plugins` devuelve `web_entry` cuando el plugin está `loaded`.

## 2. El módulo

```js
import { definePlugin } from "/js/plugins.js";   // lo único que se importa del shell

export default definePlugin({
  id: "mi-fuente",
  webApi: 1,
  icons: { "mi-icono": () => canvas },          // HTMLCanvasElement (usado en 3D y 2D)
  widgets: [{
    id: "resumen", title: "Mi widget", category: "agua", span: 6, order: 40, pages: ["panel"],
    async render(el, ctx) { /* pinta dentro de el */ },
  }],
  overlays: [{
    id: "puntos", label: "Mis puntos", defaultOn: false, refreshMs: 60000, attribution: "Fuente X",
    load: async (ctx) => (await ctx.api("/x/mi-fuente/puntos")).data,     // lista de elementos
    mark: (item) => ({ lon: item.lon, lat: item.lat, alt_m: 0, color: "#ff0", size: 6, label: item.name,
                       icon: "mi-icono", rotation: 0, scale: 0.6, labelMaxDistance: 4e5 }),
    pick: (item, ctx) => ctx.ui.show(`<b>${ctx.esc(item.name)}</b>`),     // al hacer clic
    status: (items) => `${items.length} puntos`,                          // texto de la barra de estado
    // Opcional (v0.11.0): polígonos y líneas, p. ej. el cono de un ciclón. coords = [[lon, lat], …]
    shapes: (items) => [{ type: "polygon", coords: [[-10, 35], [5, 35], [5, 44]], color: "#bf5af2", fill: 0.2 },
                        { type: "line", coords: [[-10, 35], [5, 44]], color: "#fff", width: 2 }],
  }],
});
```

**Campos opcionales de `mark` (v0.12.0, aditivos):**
- `id`: identificador estable del elemento (por ejemplo, el hex ICAO o el número NORAD). Con él, el mapa 3D mueve la marca en cada recarga en lugar de borrarla y volver a crearla, así que no parpadea.
- `speed_ms`: velocidad en m/s. Con `id`, `speed_ms` > 0 y `rotation` (el rumbo en grados desde el norte), el mapa extrapola la posición entre recargas por gran círculo, como mucho 1,5 × `refreshMs`. El avión se desliza en vez de saltar.
- `rotation` se mide desde el norte geográfico: en 3D, el icono sigue apuntando bien al girar o inclinar la cámara.

**Capas de imagen y controles propios (v0.13.0, aditivos; los usa el addon `modelos`):**
- `raster(data)` → `{ bbox: [oeste, sur, este, norte], sample(lon, lat) → [r, g, b, a] | null, key?, opacity? }`. El shell pinta la imagen en teselas Mercator de 256 px en los dos motores. En 2D usa un protocolo propio de MapLibre, porque una fuente `canvas` en globo solo se ve dentro de una tesela; en 3D, `requestImage` de Cesium. Cada tesela se calcula a su zoom. Con `key` (estable para los mismos datos), las teselas ya hechas se reutilizan al animar. Con `raster`, `load` puede devolver un objeto en lugar de una lista, y `mark` pasa a ser opcional.
- `probe(lat, lon, data)` → `[{ label, value }]`: el valor de la capa en el punto que se pulsa. Sale en el panel de detalle; el shell escapa el texto.
- `controls(el, ctx)`: controles propios bajo la casilla de la capa (selectores, barra de tiempo, leyenda). `ctx.refresh()` vuelve a llamar a `load` y redibuja. El shell no los repinta mientras tienen el foco.
- `attribution` también puede ser una función `(data) => texto`, p. ej. para citar el modelo elegido.
- Al cambiar de imagen (otro `key`), la nueva carga invisible y entra en un fundido de 350 ms. Con `prefers-reduced-motion` el cambio es inmediato.

**Barra de tiempo común (v0.13.0, aditivo):** una capa con horas propias, como los pasos de una predicción, se une a la barra del mapa junto a los fotogramas del satélite, el radar y los rayos. «▶ Animar» la recorre entera, así que la capa no necesita animación propia.
- `times(data)` → `[iso, …]`: las horas que ofrece la capa.
- `time(data)` → `iso | null`: la hora que muestra ahora. Si la cambia con sus propios `controls`, la barra la sigue.
- `setTime(iso, data)` → `boolean`: ir a la hora más cercana a `iso`. Con `false` (ya estaba en ella) el shell no recarga; si no, vuelve a llamar a `load` y redibuja.

**Viento animado (fase 2 P3 / aditivo; lo usa el addon `modelos`):**
- `flow(data)` → `{ key, bbox: [oeste, sur, este, norte], nx, ny, u, v } | null`: un campo de vectores en una malla regular de latitud y longitud. `bbox` son los centros de las celdas de los extremos; `u` (hacia el este) y `v` (hacia el norte), en m/s, van fila a fila de norte a sur, de oeste a este (`nx × ny`; `NaN` donde no hay dato). Con otro `key`, el shell cambia de campo sin reiniciar las partículas.
- El shell lo anima con unas 50.000 partículas en la GPU (`js/wind.js`, WebGL2 con texturas float), en 2D como capa propia de MapLibre bajo las líneas de la capa y en 3D en un lienzo encima del globo. Solo nacen en la parte visible y su velocidad en pantalla depende del zoom. Con `prefers-reduced-motion` no avanzan: quedan como trazos que marcan la dirección. Sin WebGL2 con texturas float, se avisa una vez y el resto de la capa sigue.

**Cómo se ven las marcas (/ sin cambios en el contrato):**
- Las marcas **sin `id` ni `icon`** (cámaras, estaciones, avisos) se agrupan de lejos en una burbuja con su número, en los dos motores. Al pulsarla, el mapa se acerca hasta separarlas. Las de `id` o `icon` (aviones, satélites) nunca se agrupan.
- `labelMaxDistance` (metros) también decide en 2D desde qué zoom se lee el nombre de la marca (su equivalente en zoom). Sin él, 200 km para las marcas fijas y 400 km para las de `id` o `icon`.
- La marca pulsada queda seleccionada con un anillo y su `label` encima de todo. Si tiene `id`, la selección la sigue al moverse y se conserva al cambiar 2D/3D.

**`ctx` (estable dentro de `webApi 1`):**

| Campo | Qué es |
|---|---|
| `api` y `qs` | Cliente de `/v1` (usa la sesión del dueño) y constructor de query strings |
| `esc` | Escapa texto para HTML (**úsalo siempre** con datos externos) |
| `fmtTime`, `compass`, `toast`, `typeLabel` y `WMO` | Utilidades de formato y avisos |
| `chart`, `timeAxis` y `valueAxis` | ECharts con el tema de la web |
| `icon(nombre, clase?)` | Icono del sprite de la web como `<svg>` (temas y `sol`, `luna`, `mas`, `recargar`…; ver `icons/sprite.svg`) |
| `location` y `app` | Solo en widgets: ubicación seleccionada y estado de la página |
| `ui.show(html)`, `ui.set(id, html)` y `ui.drawTrail(puntos)` | Solo en capas: panel de detalle y estela en el mapa |
| `satellite` | Solo en capas: satellite.js (SGP4) del vendor |

**Campos del widget:**
- `category` (opcional): uno de los temas `tiempo`, `agua`, `mar`, `montana`, `cielo`, `aire`, `riesgos`, `trafico`, `ciudad`, `energia` o `camaras`. Da el icono y el color de la tarjeta. Si falta, sale de la `category` del `plugin.yaml` (`weather` → tiempo, `hazards` → riesgos, `space` → cielo, `tracking` → trafico, `city` → ciudad, `energy` → energia).
- `pages` son las páginas **por defecto** del widget (`panel`, `ficha` = Lugar, `riesgos`; sin `pages`, el Panel). El usuario las cambia en Ajustes → Páginas (orden, visibles y tamaño S, M o L).
- Además, cada widget aparece siempre en la página de su tema (`#tema/<category>`). El menú «Temas» solo lista los temas que aporta algún addon activo.
- `refreshMs` (opcional, mínimo 30000): el shell repinta el widget cada tanto mientras se vea y la pestaña esté visible.
- Los widgets se pintan **al acercarse a la pantalla** (perezosos): `render` no se llama para los que el usuario no ve.
- La tarjeta la pinta el shell: cabecera con el icono del tema y el título, y un esqueleto de carga mientras `render` trabaja.
- Para colores, usa los tokens de `css/app.css` en lugar de valores fijos. Así el widget sigue el tema claro u oscuro:
  - niveles: `--lvl-green`, `--lvl-yellow`, `--lvl-orange`, `--lvl-red`, `--lvl-none`;
  - texto: `--ok`, `--warn`, `--err`;
  - superficies: `--panel`, `--panel-2`, `--line`, `--muted`;
  - el acento del tema: `--cat`.

Las capas devuelven **marcas genéricas**, y el shell las dibuja igual en Cesium (3D) y MapLibre (2D). Así un plugin no depende de ningún motor de mapa.

## 3. Garantías del shell

- Solo se importan los plugins con estado `loaded`.
- Si un módulo falla al importarse, o un widget al pintarse, el error aparece en **Fuentes** (columna *Web*) y en un aviso. El resto de la web sigue funcionando.
- Las librerías (ECharts, Cesium, MapLibre y satellite.js) son locales (`vendor/`). La CSP prohíbe código de otros orígenes, así que **un plugin web no puede cargar scripts de un CDN**.
- `tests/test_plugin_conformance.py` comprueba que `web.entry` existe, que declara `webApi: 1` y que solo importa `/js/plugins.js` (o ficheros propios con `./`).

Un cambio incompatible en `ctx` o en `definePlugin` exige `webApi 2` y mantener la 1 durante una versión *minor*.

## 4. Estado de la vista en la URL

El mapa guarda en el hash la cámara, el motor, las capas, la hora de cada capa y las superposiciones:

```
mapa.html#40.4168,-3.7038,7.00;v=2d;l=eumetview.geocolour;t=eumetview.geocolour@2026-10-20T11:00:00Z;o=quakes,adsb-lol.aircraft
```

El enlace se puede compartir. Al cambiar entre 3D y 2D se conservan la posición, las capas y la hora.

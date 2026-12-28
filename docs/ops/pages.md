# Edición web (GitHub Pages)

> Esta es la edición **Transporte** de la familia Otea (Trenes de Renfe y FGC en vivo, incidencias de carretera, cámaras de tráfico y las alertas que afectan a la red.) Solo ingiere los plugins de su tema; el resto están en `disabled_plugins` de `infrastructure/pages/pages.yaml`. Las demás ediciones y el proyecto completo están enlazados en el README.

Otea tiene dos ediciones con el mismo código:

| | Local (servidor propio) | Web (GitHub Pages) |
|---|---|---|
| Coste | Tu equipo | 0 € (repositorio público) |
| Lugares | Los tuyos | Las 50 capitales de provincia, Ceuta, Melilla, Mérida y Santiago (54), y «Mi ubicación» de cada visitante |
| Frecuencia | Tiempo real | Cada 30 min (el cron de Actions se retrasa de 5 a 20 min) |
| Escrituras, admin, keys propias | Sí | No (solo lectura) |
| Mapa | Todas las capas, con caché | Capas abiertas, directas desde su origen |
| Historial | Ilimitado | Datos abiertos en la rama `data` y en Releases |

## Cómo funciona

```
pages.yml       (cada 30 min)   caché de Actions → pages_run.py setup/ingest → export_static.py → privacy_check → Pages
open-data.yml   (cada día)      open_data.py → privacy_check → rama data · Release «predicciones-AAAA-MM» · Release «base» (lunes)
```

- **Base:** una SQLite en la caché de Actions. Si se pierde, `open_data.py import` la reconstruye desde la rama `data`.
- **Ciudades y ritmo:** `infrastructure/pages/ciudades.yaml` (generado con `tools/pages_cities.py`) y
  `infrastructure/pages/pages.yaml`, con los plugins desactivados, las tareas que no se lanzan, los ajustes de cada
  plugin (reparto de la cuota de Open-Meteo), la privacidad y los datos abiertos.
- **Web:** `tools/export_static.py` copia `apps/web/static`. La V2 es el panel, la V1 está en `clasica/` y la portada es
  la de comunidades (`apps/web/static/pages/`). Guarda cada respuesta de `/v1` que usa la web en `v1data/`.
  - El service worker de Pages (`pages/sw-core.js`) contesta a la web como si hubiera servidor.
  - «Mi ubicación» y los lugares que busca el visitante se guardan **solo en su navegador**. Sus datos se piden en
    vivo a Open-Meteo, que no usa key; el resto sale de la ciudad exportada más cercana.
- **Datos abiertos:** CSV.gz por ciudad y año (histórico) y por día (reciente), con `datapackage.json`, `README.md`
  y `LICENCIAS.md`. Las predicciones van en Releases porque crecen demasiado para git.

## Portada y menús por edición

- **Portada:** un mapa 2D en vivo a la izquierda y las alertas a la derecha. Según la edición se pinta lo que importa:
  avisos y temperatura (Tiempo), avisos y eventos (Alertas), trenes y avisos de la red (Transporte). El botón *Mundo*
  cambia a una imagen del mundo con los eventos recientes. Los datos van en `pages/resumen.json` (avisos agrupados,
  eventos de 30 días y trenes con retraso), que escribe `tools/export_static.py`.
- **Menú:** `pages/edition.js` deja en la barra lateral y en las cabeceras solo las secciones de la edición y en su orden.
  Se puede sustituir con `edition.nav` (lista de claves de sección, o `{key, label}`) en `static.json`.
- **Capas rápidas del mapa:** cada edición ofrece sus perfiles y su barra de botones (`EDITION_MAP` en `js/profiles.js`;
  `edition.map` en `static.json` lo sustituye). Sin edición, el mapa conserva todo.
- **Vistas propias:** `v2/transporte.html` (cifras de la red, retrasos, alertas y tabla de trenes) y `v2/alertas.html`
  (avisos por zona y eventos), que se exportan con el resto de la web.

## Privacidad y keys

- Las keys solo están en los **secretos del repositorio** (`AEMET_API_KEY`, opcional) y llegan a la ingesta como
  `DT_SECRET_*`. El navegador nunca recibe una key.
- `tools/privacy_check.py` revisa el sitio, la rama `data`, las predicciones y el volcado de la base antes de
  publicar. Busca los lugares de `privacy` en `pages.yaml` (en el contenido y en los nombres de fichero) y el
  valor de cada secreto (en claro, codificado en la URL y en base64). Si encuentra algo, el workflow para.
- Ningún lugar personal de la edición local entra en la web. La semilla se exportó sin ellos.

## Puesta en marcha

1. Crea el repositorio **público** en GitHub, con el mismo nombre que `site.base` en `pages.yaml`, y sube `main`. La rama
   `data` nace sola con el primer *Datos abiertos*.
2. *Settings → Pages → Source:* **GitHub Actions**.
3. *Settings → Secrets and variables → Actions:* `AEMET_API_KEY` (opcional).
4. *Settings → Code security:* comprueba que *Secret scanning* y *Push protection* están activos.
5. *Actions → Pages → Run workflow*. Al acabar, la web está en `https://<usuario>.github.io/<repositorio>/`.
6. *Actions → Datos abiertos → Run workflow* (o espera a su hora programada).

Otea Global está pensado para instalarse en local, así que allí los dos flujos solo se lanzan a mano. Para que publique
solo, añade a cada uno un `schedule` como el de las ediciones temáticas.

Con otro nombre de repositorio o un dominio propio, cambia `site.base` en `pages.yaml`.

## Probar en local

```powershell
$env:DT_HTTP_REPLAY="fixtures"; $env:DT_DATA_DIR="$env:TEMP\otea-pages"     # sin red, con las fixtures
python tools/pages_run.py setup
python tools/pages_run.py ingest
python tools/export_static.py --out $env:TEMP\otea-site\otea
python tools/privacy_check.py $env:TEMP\otea-site\otea
python -m http.server -d $env:TEMP\otea-site 8012       # o cualquier servidor estático
python tools/pages_ui_check.py http://127.0.0.1:8012/otea/ --live
```

## Cuota de Open-Meteo

Con 54 ciudades, el reparto de `pages.yaml` deja la ingesta en torno a 5.000 llamadas ponderadas al día, de las
10.000 del plan gratuito. Mientras se rellena el histórico ERA5 desde 1940 de las ciudades nuevas, se suman
2.500 al día. Son unas 2.270 por ciudad, así que completarlo lleva varias semanas, y entretanto la web muestra el
historial que ya hay. «Mi ubicación» no gasta esta cuota: la pide el navegador de cada visitante.

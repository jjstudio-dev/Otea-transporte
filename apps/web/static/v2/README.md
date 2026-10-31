# Otea · Panel 2.0

Versión independiente del panel, creada el 22 de octubre de 2026. Otea se utiliza como identidad visual provisional; no renombra el proyecto ni sus paquetes.

## Abrir

Es el panel principal: con el servidor habitual (`.venv/Scripts/python tasks.py dev`), http://127.0.0.1:8000/ salta a /v2/.
La V1 queda como «panel clásico»: botón «Clásico» en la barra superior (o http://127.0.0.1:8000/?ui=clasica) y, desde la V1, «Panel nuevo» para volver. La elección se guarda en `otea.ui` (`../js/ui-choice.js`). En Pages, la V1 está en `clasica/`.

## Alcance

- Solo archivos nuevos dentro de `apps/web/static/v2/`; sin cambios de backend, dependencias, migraciones ni hojas de estilo compartidas.
- Inicio compacto: paisaje con tiempo actual, atención cercana, previsión breve y progreso de preparación. No se vuelve a montar debajo el panel V1 ni sus widgets.
- Meteorología: condiciones detalladas, horas, 7/10 días, comparación de modelos y widgets de tiempo. Lugar: ficha del municipio y servicios. Riesgos: avisos, eventos y widgets de riesgos.
- Cada widget tiene un destino por categoría: tiempo → Meteorología; ciudad → Lugar; riesgos → Riesgos; agua, mar, montaña, aire, cielo, tráfico, cámaras y otras categorías → su tema. El directorio ofrece enlaces a esos destinos, sin duplicar pantallas.
- Pestañas completas: Lugar, Riesgos (cerca/mundo), Temas dinámicos, Clima e históricos y Ajustes (ubicaciones, páginas, addons, apariencia, fuentes, acceso/apps).
- `workspace.js` reutiliza Clima, Eventos y Ajustes de `../js/pages/`, ECharts y el registro de plugins. `weather-details.js` y `risk-details.js` adaptan las vistas de previsión/riesgos para seleccionar solamente los datos de su sección. `sections.js` monta Lugar, el directorio de temas y la página propia de preparación.
- Búsqueda y alta de ubicaciones desde el selector. Los cambios explícitos en Ajustes usan las mismas operaciones de la API que la V1.
- La apariencia y la ubicación seleccionada de la V2 se guardan bajo `otea.v2.*`. Las unidades, configuración de instancia, preferencias de widgets, mapa y kit de emergencia conservan los datos compartidos de la aplicación. Cambiarlos desde Ajustes afecta a la misma instancia.
- Mapa V2 propio (`mapa.html`) con los motores, capas, superposiciones, filtros y animaciones existentes. Usa el motor compartido `../js/map.js` con rutas de vendor conservadas mediante la base del documento.
- Emergencia V2 propia (`emergencia.html`): avisos, teléfonos, servicios cercanos y los 12 elementos del kit existente. El checklist corto del resumen sigue siendo independiente.
- Sin datos inventados ni respaldo automático con datos de muestra. Se muestran los errores y datos ausentes; el indicador de conexión significa conexión al servidor, no garantía de actualidad de todas las fuentes.
- Actualización del inicio cada cinco minutos mientras está visible. Las otras secciones mantienen el refresco de sus widgets y el botón manual, sin desmontar formularios por el temporizador del inicio. El modo emergencia tiene un service worker limitado a `/v2/`, que conserva la página y sus últimas respuestas tras una visita online. Marca los datos recuperados como offline y nunca borra las cachés del panel original. El resto de la aplicación necesita conexión con el servidor.

## Diseño y recursos

Cristal translúcido, tonos bosque y salvia, paisaje editorial, iconos SVG propios y controles adaptados a móvil. Inspiración: [Meet Liquid Glass, Apple](https://developer.apple.com/videos/play/wwdc2025/219/).

Fotografía decorativa alojada localmente: [imagen original de Unsplash](https://images.unsplash.com/photo-1464822759023-fed622ff2c3b). Descargada a 2200 px, calidad 85. No representa la ubicación del usuario ni las condiciones actuales. Referencia de uso: https://unsplash.com/license.

## Verificación

Comprobado con Chromium/Playwright contra la API local:

- Tras reorganizar: los 20 widgets disponibles para esta ubicación están presentes exactamente una vez entre sus secciones de destino, sin duplicados ni pérdidas. El inicio tiene cuatro bloques y ningún segundo panel debajo.
- Preparación es una página propia; sus seis apartados guardan y actualizan el indicador del inicio. Los enlaces antiguos a temas de tiempo, ciudad y riesgos redirigen a su sección principal.
- 21 rutas de escritorio, incluyendo temas y los seis apartados de Ajustes, sin errores JavaScript.
- Panel, Temas, Riesgos, Clima, Ubicaciones y Addons a 390 px sin desbordamiento horizontal.
- Mapa: 29 controles de capa, 11 superposiciones, render de MapLibre 2D y Cesium 3D sin errores JavaScript.
- Emergencia: cinco bloques, 12 elementos del kit, recarga sin red con copia guardada y aviso offline; móvil sin desbordamiento.
- En la primera entrega también se comprobaron el selector de ubicación, las variables/periodos, la tabla, los temas, la persistencia del checklist y los estados de fuente no disponible y lista de ubicaciones vacía.

Capturas en `data/ui_shots/v2/`. Auditoría de la distribución actual: `data/v2_organization_audit.py`; mapa/emergencia: `data/v2_suite_audit.py`. `data/v2_audit.py` registra la distribución anterior y su comparación con el panel V1. No son assets de producción. El número de módulos y capas cambia con los addons activos y sus coberturas.

## Continuación

Los plugins, Clima, Eventos y Ajustes comparten lógica con la V1. Al ampliar las vistas de previsión/riesgos, mapa/login o emergencia en V1, comprobar también sus adaptadores V2. La V1 sigue disponible como vista clásica.

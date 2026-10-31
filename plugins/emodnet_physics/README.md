# EMODnet Physics

Plugin `emodnet-physics`, creado con el generador del proyecto (sin regenerar el catálogo).
Consulta una colección concreta de **nivel del mar medido**, no predicción ni oleaje.
Una petición por hora (minuto 17 UTC) y al arrancar; área `[-19, 27, 5, 44.5]`,
ventana de 48 horas y última muestra por proveedor, plataforma y sensor.
El rectángulo incluye costas de países vecinos; no es un inventario de estaciones españolas.

## Acceso y limitaciones verificadas el 23-10-2026

- [Documentación oficial de servicios](https://emodnet.ec.europa.eu/en/emodnet-web-service-documentation).
- [Dataset ERD_EP_SLEV_NRT_60m](https://erddap.emodnet-physics.eu/erddap/tabledap/ERD_EP_SLEV_NRT_60m.html).
- [Metadatos y licencia](https://erddap.emodnet-physics.eu/erddap/info/ERD_EP_SLEV_NRT_60m/index.html).
- Endpoint JSON: `/erddap/tabledap/ERD_EP_SLEV_NRT_60m.json`; sin cuenta ni clave.
- Los metadatos declaran **Creative Commons Attribution Share-Alike** y enlazan
  `http://www.opendefinition.org/licenses/cc-by-sa`; no indican versión. Otea conserva
  esa denominación y atribuye a EMODnet Physics y a los proveedores (`SOURCE`). Las
  fixtures de datos y sus transformaciones conservan las condiciones de esa licencia.
- El servidor `prod-erddap.emodnet-physics.eu` publicado en el directorio oficial
  contiene otros productos; no se presupone que aloje esta colección NRT.
- Las consultas regionales de 22–23 de octubre de 2026 y de 1–23 de octubre devolvieron
  HTTP 404 con el mensaje específico de ERDDAP de ausencia de resultados. La colección
  de cinco minutos declara fin de cobertura en septiembre de 2023. La de sesenta minutos
  declara un máximo en 2034, que no prueba disponibilidad actual; se rechazan fechas futuras.
- La descarga histórica de 15–17 de septiembre de 2023 sí devuelve **162 registros**, con
  proveedores `instac`, `ioc` y `tad`, incluyendo puntos en Península, Baleares y Canarias.
  No se afirma cobertura actual ni se cambian sus fechas en replay.

## Contrato y calidad

`GET /v1/x/emodnet-physics/estaciones` (`read:weather`) devuelve `data.stations` con ID
estable, proveedor/plataforma/sensor, latitud, longitud, instante UTC de medición, nivel
en metros, flags QC, edad, estado y enlace a la muestra original. La fecha de consulta
va separada en `fetched_at`; `meta.freshness` mide la ingesta y cada `status` mide el dato.

El nivel está referido al datum local **no especificado** en esta colección. No es altitud
absoluta ni altura de ola; no comparar estaciones ni usar para navegación. Se conservan
ceros y niveles negativos. Valores ausentes, no finitos, de relleno o rechazados por QC
se muestran como `null`. QC 0/ausente se etiqueta «sin validar»; 1/2 como bueno/probablemente
bueno. Los demás flags de valor se rechazan conservadoramente, sin declararlos buenos.
Fechas, posiciones o identificadores inválidos se descartan y cuentan. No se inventan
nombres de estaciones ni zonas a partir de coordenadas.

Un cambio de esquema o unidad y una respuesta con todas las filas inválidas falla la ingesta
y conserva la captura anterior. Un 404 genérico es un fallo; el 404 específico «sin resultados»
es una consulta vacía válida. Sin captura previa, la API devuelve 503. Las observaciones
válidas se guardan como `measured`, variable `sea_level`, en el almacén del SDK.

Widget en el tema Mar y capa opcional del mapa por `webApi 1`, sin cambios del shell.
Los datos externos se escapan. No se realizan peticiones externas desde el navegador.
No se añade exportación a Pages: la integra el responsable del exportador junto con las
condiciones de atribución y compartir igual.

## Procedencia de las fixtures

Capturadas del servicio el 23-10-2026. JSON reformateado con sangría, sin cambiar valores.

```text
https://erddap.emodnet-physics.eu/erddap/tabledap/ERD_EP_SLEV_NRT_60m.json?PLATFORMCODE,SOURCE,SENSOR,time,TIME_QC,latitude,longitude,POSITION_QC,SLEV,SLEV_QC&latitude>=27&latitude<=44.5&longitude>=-19&longitude<=5&time>=2023-09-15T00:00:00Z&time<=2023-09-17T00:00:00Z&orderByMax(%22PLATFORMCODE,SENSOR,time%22)
```

La consulta de producción añade `SOURCE` al agrupamiento, para no mezclar proveedores.
`metadata_2026-10-23.json` viene de `/erddap/info/ERD_EP_SLEV_NRT_60m/index.json`.
`empty_2026-10-23.txt` conserva la respuesta 404 para la misma consulta con intervalo
`2026-10-22T00:00:00Z` a `2026-10-23T00:00:00Z`.

| Fichero | SHA-256 |
|---|---|
| `slev_2023-09-17.json` | `f7647d563f814adabe3783ff8420032e70cd4aa9437d1acdcb85786a18ca3a3a` |
| `metadata_2026-10-23.json` | `04a0aaf1bed3661e4ca1c740f27ae5c7c811add6529b726ddeec8554cdb2371c` |
| `empty_2026-10-23.txt` | `91a874ab5f56513a73c2fdae638df4efd591e49e08a2555c9ecf0b9796cb7e45` |

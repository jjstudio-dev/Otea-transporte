# PORTUS ·  /  / EXTRA-008

**Estado: bloqueado por condiciones de distribución; no es un plugin instalado.**
Revisión del 23-10-2026. No se añade manifiesto, tarea de descarga ni datos redistribuidos.

Fuentes oficiales verificadas:

- [Oceanografía de Puertos del Estado](https://www.puertos.es/servicios/oceanografia).
- [Visor PORTUS](https://portus.puertos.es/).
- [FAQ y condiciones de descarga](https://www.puertos.es/servicios/oceanografia/faqs).

La FAQ describe redes de boyas y mareógrafos y descarga gratuita de series desde
«Datos Históricos». En sus condiciones exige atribución y limita el uso al propósito
de la descarga; expresamente no permite transferir esos datos a terceros. Esto no
acredita permiso para redistribuirlos mediante la API de Otea o GitHub Pages.
No se extrapola esta condición a todos los productos de Puertos del Estado: hay que
identificar un producto y distribución concretos con términos compatibles.

Siguiente acción del usuario/integrador: obtener un permiso o una distribución con
licencia explícita que cubra boyas/mareógrafos, caché, API y, si se desea, Pages.
Después: verificar endpoint/formato, capturar fixture autorizada y crear el plugin con
tests y replay. No se han aceptado condiciones en nombre del usuario ni se ha contactado
con el organismo.

Catálogo: mantener /EXTRA-008 pendiente, con este bloqueo; no marcarlo integrado
por la mera existencia del visor ni confundirlo con los datos agregados por EMODnet.

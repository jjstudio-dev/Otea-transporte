# NAVAREA III ·  /  / EXTRA-007

**Estado: distribución técnica localizada; licencia de reutilización pendiente de
acreditar. No es un plugin instalado.** Revisión del 23-10-2026.

Fuentes oficiales verificadas:

- [Radioavisos en vigor](https://armada.defensa.gob.es/ihm/Aplicaciones/Navareas/Index_Navareas_xml.html).
- [XML utilizado por la aplicación oficial](https://armada.defensa.gob.es/ihm/XML/Index_navareas_esp.xml).
- [Aviso legal específico de la Armada](https://armada.defensa.gob.es/ArmadaPortal/page/Portal/ArmadaEspannola/iniciolegal/).

El endpoint XML respondió HTTP 200. La raíz `relacion` indica `fecha='22/10/2026'`,
`ultimo` indica `0162`, y cada `navarea` contiene `id_nav`, `fecha_emi` (solo fecha,
sin hora), `asunto`, `loca` y texto CDATA con saltos HTML. Las coordenadas vienen en
el texto, con formatos distintos: grados/minutos, coma o punto decimal y separadores
de guion o espacio. Hay avisos regionales sin posición puntual. No se debe inventar
hora de emisión ni sustituir una zona por un punto ficticio.

El aviso legal específico reserva los derechos y no aporta una autorización explícita
de redistribución de estos avisos en la revisión realizada. No se aplica por analogía
una licencia de otra web del Ministerio. **No se afirma que todo uso esté prohibido**:
falta acreditar las condiciones para este producto, como exige B3.

Siguiente acción del usuario/integrador: confirmar con IHM una licencia o permiso
que cubra reproducción, normalización, caché y API. Después: fixture autorizada,
parser XML sin entidades externas, fechas con su precisión original, extracción
conservadora de geometría y sustitución completa del listado en vigor para retirar
avisos cancelados. La vigencia debe corresponder a la fecha del boletín; una descarga
nueva no convierte un boletín antiguo en actualizado.

El IHM advierte que la consulta web no sustituye la recepción de radioavisos por
SafetyNET. Mantener ese aviso y el enlace oficial en la futura vista.
No se incorpora el XML a las fixtures del repositorio mientras falte acreditar
redistribución. No se ha contactado con el organismo.

Catálogo: /EXTRA-007 sigue pendiente; anotar distribución XML localizada y
licencia pendiente, sin afirmar que exista un conector operativo.

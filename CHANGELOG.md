# Cambios

## 1.1.1

- Una sola imagen de Docker y un solo `docker-compose.yml`, válidos para cualquier equipo con Docker. Se retiran los ficheros específicos por plataforma de la 1.1.0.
- Vigilancia aérea: los vuelos bajos y avisos cerca de tus ubicaciones ya no se pierden durante los primeros minutos tras encender el equipo.
- La copia desde PostgreSQL con PostGIS ya no incluye una columna interna calculada.

## 1.1.0

- Otea se instala con un solo fichero en Docker, Portainer, Proxmox, Synology, TrueNAS, CasaOS, ZimaOS y Unraid. Ver `deploy/README.md`.
- La primera contraseña se crea desde la propia web, sin terminal, durante los 30 minutos siguientes al arranque. También se puede fijar con `DT_PASSWORD`.
- La imagen de Docker admite `PUID`, `PGID` y `TZ`, y guarda todo en `/data` y `/config`. La predicción en malla va incluida, apagada por defecto.
- Las etiquetas de la imagen pasan a ser `X.Y.Z`, sin la «v», además de `latest`.

## 1.0.2

- El visor de Transporte con aviones y aeropuertos llega también a Otea Global.
- Otea Global es el proyecto para instalar en tu equipo: su web de GitHub Pages ya no se publica sola, solo a mano.
- Los enlaces entre ediciones llevan solo a las que ya están publicadas.
- La web pública ya no dice que está alojada en tu servidor, y la portada separa bien los textos de los botones.
- La versión que muestra el programa coincide con la publicada, y cada release incluye sus notas.
- La instalación de desarrollo (`.[dev]`) trae todo lo que necesitan las pruebas.

## 1.0.1

- Transporte: visor con un solo mapa, aviones, aeropuertos y el trazado de las líneas de Cercanías; ficha del tren ampliada.
- Vista de Alertas nueva, con avisos por zona y eventos por periodo y tipo.
- Fuentes nuevas: aeropuertos, bicis, OpenSky, AIS (con clave), tsunamis, volcanes y MeteoGalicia.
- Portada con mapa en vivo y menús propios de cada edición.
- Arreglado el contorno negro de las etiquetas 3D en Brave.

## 1.0.0

Primera versión pública.

- Panel con tiempo actual, previsión multimodelo, historial desde 1940, eventos y avisos.
- Mapa 2D y 3D con capas de satélite, radar, rayos, viento, oleaje, terremotos y avisos.
- Core pequeño con plugins: fuentes oficiales y abiertas de tiempo, mar, aire, riesgos, cámaras, radio y más.
- Edición local (servidor propio) y edición web en GitHub Pages con datos abiertos.

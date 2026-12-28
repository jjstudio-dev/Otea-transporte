# Instalar Otea con Docker

La imagen es `ghcr.io/jjstudio-dev/otea` (amd64 y arm64). Es **un solo contenedor**, sin privilegios.

1. Guarda [docker-compose.yml](../docker-compose.yml) en una carpeta y ejecuta `docker compose up -d`, o pégalo en tu
   gestor de contenedores.
2. Abre `http://IP-DEL-EQUIPO:8321` y crea la contraseña. Hazlo nada más instalar: por seguridad solo se puede durante
   los primeros 30 minutos; si se pasan, reinicia el contenedor. También puedes fijarla antes con `OTEA_PASSWORD`.

Para cambiar el puerto, define `OTEA_PORT`. Para actualizar: `docker compose pull` y `docker compose up -d`.

Si en vez de volúmenes usas carpetas propias, pon en `PUID` y `PGID` el usuario y el grupo dueños de esas carpetas.

## Ajustes

| Variable | Por defecto | Para qué |
|---|---|---|
| `PUID`, `PGID` | 1000 | Usuario y grupo dueños de los datos |
| `TZ` | `Etc/UTC` | Zona horaria |
| `DT_PASSWORD` | vacía | Contraseña inicial (10 caracteres o más). No cambia una que ya exista |
| `DT_SETUP_WINDOW_MIN` | 30 | Minutos para crear la contraseña desde la web; 0 = nunca |
| `DT_SECRET_AEMET_API_KEY` | vacía | Clave gratuita de AEMET (opcional) |
| `DT_DISABLED_PLUGINS` | `["modelos"]` | Plugins apagados. `[]` activa también la predicción en malla: ~500 MB de descarga por pasada |

| Ruta | Contenido |
|---|---|
| `/data` | Base SQLite, copias diarias (`backups/`) y caché del mapa. Es lo que hay que conservar |
| `/config` | `secrets/` (una clave por fichero) y `plugins/` (tus plugins) |

Cambiar una contraseña olvidada: `docker exec -it -u 1000:1000 otea otea user set-password` (con tu `PUID:PGID`).

No abras Otea directamente a internet: úsala en tu red, por VPN o detrás de un proxy con HTTPS.

# Otea Transporte — Trenes, carreteras y cámaras, con las alertas que afectan al viaje.

Edición temática de la familia **Otea**: *Tu observatorio del entorno*. Muestra solo lo de su tema, con el mismo diseño
que el resto, y guarda su propio historial de datos abiertos.

**Web:** <https://jjstudio-dev.github.io/Otea-transporte/> · **Datos abiertos:** rama `data` y Releases de este repositorio

## Así se ve

Pulsa una imagen para ampliarla.

<table>
<tr><td width="50%"><a href="capturas/transporte.jpg"><img src="capturas/transporte.jpg" alt="Trenes en vivo: Retrasos, cancelaciones e incidencias"></a><br><b>Trenes en vivo</b><br>Retrasos, cancelaciones e incidencias</td><td width="50%"><a href="capturas/alertas.jpg"><img src="capturas/alertas.jpg" alt="Alertas de la red: Avisos, carreteras e incendios"></a><br><b>Alertas de la red</b><br>Avisos, carreteras e incendios</td></tr>
<tr><td width="50%"><a href="capturas/trenes.jpg"><img src="capturas/trenes.jpg" alt="Mapa de trenes: Posición de cada tren y su retraso"></a><br><b>Mapa de trenes</b><br>Posición de cada tren y su retraso</td><td width="50%"><a href="capturas/aviacion.jpg"><img src="capturas/aviacion.jpg" alt="Aviación: Aviones y aeropuertos"></a><br><b>Aviación</b><br>Aviones y aeropuertos</td></tr>
<tr><td width="50%"><a href="capturas/ciudad.jpg"><img src="capturas/ciudad.jpg" alt="Ciudad: Estaciones de bicis compartidas y Cercanías"></a><br><b>Ciudad</b><br>Estaciones de bicis compartidas y Cercanías</td></tr>
</table>

## Qué encontrarás

- Trenes en vivo y puntualidad
- Incidencias de carretera
- Cámaras de tráfico
- Avisos oficiales
- Nieve en puertos de montaña
- Incendios cerca de la red
- Zonas inundables
- Apagones

Cada día se publican los datos en abierto (CSV por ciudad y día). Las 54 ciudades son las capitales de provincia más
Ceuta, Melilla, Mérida y Santiago; «Mi ubicación» y los lugares que busques se quedan solo en tu navegador.

## Qué no está aquí

Barcos en vivo (datos cada minuto y claves propias), aviones en directo (en Pages, una instantánea cada 30 min), bicis libres por estación, API para tus apps. Para eso está **Otea Global**: [https://github.com/jjstudio-dev/otea](https://github.com/jjstudio-dev/otea#instalar).

## Familia Otea

| Edición | Qué es | Web | Repositorio |
|---|---|---|---|
| Otea Global | Todo Otea: tiempo, transporte, alertas y entorno. Instalable en tu servidor con todas las capas. | Se instala en tu equipo | [otea](https://github.com/jjstudio-dev/otea) |
| Otea Tiempo | Previsión de varios modelos, observaciones, aire, nieve, mar y satélite de 54 ciudades de España. | [jjstudio-dev.github.io/Otea-tiempo/](https://jjstudio-dev.github.io/Otea-tiempo/) | [Otea-tiempo](https://github.com/jjstudio-dev/Otea-tiempo) |
| **Otea Transporte** | Trenes de Renfe y FGC en vivo, incidencias de carretera, cámaras de tráfico y las alertas que afectan a la red. | [jjstudio-dev.github.io/Otea-transporte/](https://jjstudio-dev.github.io/Otea-transporte/) | [Otea-transporte](https://github.com/jjstudio-dev/Otea-transporte) |
| Otea Alertas | Terremotos, incendios, inundaciones, ríos y embalses, nieve, espacio, apagones y radio, cerca de cada ciudad. | Próximamente | Próximamente |

## Cómo se actualiza

Un flujo de GitHub Actions (`.github/workflows/pages.yml`) ingiere las fuentes de este tema cada 30 minutos, exporta la
web estática y la publica en GitHub Pages; otro (`open-data.yml`) publica cada día los datos abiertos. No ingiere tiempo propio: «Mi ubicación» lo pide en vivo el navegador a Open-Meteo.

| Fuente | Plugin | Datos |
|---|---|---|
| Trenes (Renfe) | `trenes` | Trenes de Renfe y FGC en vivo sobre el mapa: Cercanías, Rodalies y Feve, y Alta Velocidad, Larga y Media distancia. Posición, línea, retraso y cancela… |
| Carreteras (DGT) | `carreteras` | Incidencias en las carreteras de España de la DGT (DATEX II v3, cada 10 minutos): carreteras cortadas, inundaciones, desprendimientos, accidentes y fi… |
| Cámaras | `camaras` | Cámaras públicas por proveedor (DGT ~1970, Madrid, Málaga; MeteoGalicia, Sierra Nevada, IAC/GTC, Servei Català de Trànsit y Valencia (solo enlace) y E… |
| Aeropuertos y METAR | `aeropuertos` | Aeropuertos grandes y medianos de España (OurAirports, dominio público) con el último METAR de cada uno (aviationweather.gov, NOAA): viento, visibilid… |
| Bicis compartidas | `bicis` | Estaciones de bici compartida de 16 ciudades españolas (BiciMAD, Bicing, Valenbisi, Sevici, Bizi, Bilbaobizi, dBizi, Nbici…) con bicis y huecos libres… |
| Aviones (adsb.lol) | `adsb-lol` | Aviones en vivo sobre la Península, Baleares, Estrecho y Canarias, con el ritmo que permite el cupo de api.adsb.lol (500 peticiones al día por IP el 2… |
| Vigilancia aérea (emergencias, GPS, militares y vuelos bajos) | `air-watch` | Analiza los aviones en vivo de las fuentes ADS-B (adsb.lol; airplanes.live o un receptor propio cuando los haya) tras cada ingesta. Detecta squawks de… |
| Aviones (OpenSky Network) | `opensky` | Aviones en vivo sobre la Península, Baleares y Canarias según OpenSky Network, otra red de receptores distinta de adsb.lol. La API anónima da 400 créd… |
| Barcos en vivo (AIS) | `ais` | Barcos en vivo sobre las aguas de España (Península, Baleares, Estrecho y Canarias) con AIS vía AISStream: posición, rumbo, velocidad, tipo de buque y… |
| Meteoalarm (avisos oficiales de AEMET y Europa) | `meteoalarm` | Avisos meteorológicos oficiales vigentes y próximos (lluvia, viento, tormentas, nieve, calor, frío, costeros, aludes…) con su nivel amarillo, naranja… |
| Nieve (estaciones de esquí) | `nieve` | Estaciones de esquí del Pirineo y Andorra, Sierra Nevada y el centro, el norte y la cordillera Cantábrica, y los Alpes (catálogo de 48 en estaciones.y… |
| Incendios (NASA FIRMS, VIIRS NOAA-20/21) | `firms` | Focos de calor activos detectados por VIIRS a bordo de NOAA-20 y NOAA-21 (S-NPP NRT deja de distribuirse el 01-11-2026). Ficheros públicos de 24 h de… |
| Zonas inundables (SNCZI) | `inundables` | ¿Está cada ubicación en zona inundable? Láminas oficiales del Sistema Nacional de Cartografía de Zonas Inundables (MITECO) para 10, 100 y 500 años de… |
| Red Eléctrica (REData) | `ree` | Sistema eléctrico peninsular: precio PVPC y del mercado spot (hoy y mañana), demanda real cada 5 min y prevista, y fracción renovable diaria de la gen… |
| Apagones (luz e Internet) | `apagones` | Caída brusca de la demanda eléctrica peninsular frente a la prevista de REE (huella de un apagón; usa las series del addon ree) y cortes de Internet p… |

Los plugins de otros temas siguen en el código pero desactivados en `infrastructure/pages/pages.yaml`
(`disabled_plugins`); para ampliarla basta con quitarlos de esa lista, o instalar Otea Global.

## Probarlo en tu equipo

```bash
python -m venv .venv && .venv/bin/python -m pip install -e ".[dev]"     # Windows: .venv\Scripts\python
export DT_HTTP_REPLAY=fixtures DT_DATA_DIR=/tmp/otea-pages               # sin red, con las fixtures
python tools/pages_run.py setup && python tools/pages_run.py ingest
python tools/export_static.py --out /tmp/otea-site/Otea-transporte
python -m http.server -d /tmp/otea-site 8012                              # http://127.0.0.1:8012/Otea-transporte/
```

Guía completa de la edición web: [docs/ops/pages.md](docs/ops/pages.md). Pruebas: `pytest -q` y `ruff check .`.

## Publicarlo tú

1. Crea el repositorio **público** `Otea-transporte` y sube `main` (y la etiqueta `v1.1.1`).
2. *Settings → Pages → Source:* **GitHub Actions**. *Code security:* activa *Secret scanning* y *Push protection*.
3. Secretos opcionales: `AEMET_API_KEY` (solo Tiempo) y `OTEA_PRIVACY` (lugares personales a vigilar).
4. *Actions → Pages → Run workflow* y, después, *Datos abiertos → Run workflow*.

## Licencia y datos

Código bajo [PolyForm Noncommercial 1.0.0](LICENSE.md): libre para uso personal, educativo, de investigación y sin ánimo de
lucro. Los datos son de uso **personal y no comercial**; cada fuente exige su atribución, que se muestra en la web
(`meta.license_notices`). Avisos de terceros en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

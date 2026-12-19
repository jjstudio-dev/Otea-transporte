"""Clasifica las 185 fuentes del Kit Meteo Global para Dash Tiempo.

Entrada: docs/catalogo/kit185_original.json (copia literal del kit).
Salida:  docs/catalogo/fuentes_dash.json y fuentes_dash.csv

Cada fuente recibe:
  motor      motor del core (o kit) que la ingiere
  entrega    core-motor | addon-serie | addon | kit | aparcada | descartada
  plugin     id de plugin propuesto
  region     ES | EU | Global | Fuera (regional fuera de Europa)
  prioridad  P1 | P2 | P3 | -
  fase       fase del roadmap
  notas
Uso: python docs/catalogo/scripts/clasificar_kit185.py
"""

import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Motores del core (C-*) y kits opcionales (K-*). Ver ANALISIS_KIT_185.md
MOTORES = {
    "C-REST": "Conector REST/JSON/CSV/XML declarativo (incl. dos pasos tipo AEMET, ERDDAP, paginación)",
    "C-CAP": "Lector de avisos CAP/Atom/RSS -> tabla alerts",
    "C-EVENTS": "Motor de eventos (GeoJSON/CSV con id estable, ciclo activo/caducado) -> events",
    "C-OGC": "Cliente OGC/ArcGIS: WMS/WMTS/XYZ (proxy de teselas) y WFS/OGC API Features/ArcGIS FeatureServer",
    "C-GRID": "Motor de mallas GRIB2/NetCDF/Zarr: recorte regional, PNG codificado, teselas y valores por punto",
    "C-IMAGERY": "Motor de imágenes: búsqueda STAC/OData/CMR + lectura parcial de COG + archivo por AOI",
    "C-AUTH": "Gestor de credenciales: API key, OAuth2 (CDSE, OpenSky, Earthdata), colas tipo CDS/ADS",
    "C-STREAM": "Streams persistentes: WebSocket y MQTT -> Redis/tracks",
    "C-TRACKS": "Motor de seguimiento (aviones/barcos/satélites/nodos): posición, estela, deduplicación por id",
    "C-STATIC": "Importador de datasets estáticos (GeoJSON/Shapefile/GeoParquet/GeoTIFF) -> PostGIS/PMTiles/COG",
    "C-CAMERA": "Registro de cámaras (imagen o HLS) con proxy de imagen sin archivado",
    "C-LAYER3D": "Capas 3D para Cesium (3D Tiles, terreno)",
    "K-BUFR": "Kit BUFR/WIS2 (decodificación de mensajes OMM)",
    "K-TRANSIT": "Kit GTFS-Realtime/GBFS (transporte y bicis)",
    "K-MARINE-LOCAL": "Kit embarcación local: Signal K, NMEA 0183/2000, radar marino (off-grid)",
    "WEB": "Solo enlace web, sin API utilizable",
}

# id -> (motor, entrega, plugin, region, prioridad, fase, notas)
C = {
    1: ("C-REST", "addon-serie", "aemet", "ES", "P1", "F1", "Patrón dos pasos (datos/metadatos). Observación, predicción municipal, avisos CAP, radar y rayos. Renovación de key según política AEMET oct-2026"),
    2: ("C-REST", "addon-serie", "open-meteo", "Global", "P1", "F0", "Ya implementado (current). Multi-modelo: AROME HD, ICON-EU, ECMWF, GFS, ARPEGE"),
    3: ("C-REST", "addon-serie", "open-meteo", "Global", "P1", "F1", "Histórico ERA5 por punto; base de climatología y verificación"),
    4: ("C-REST", "addon-serie", "open-meteo", "Global", "P2", "F3", "Ensemble por punto: banda p10-p90"),
    5: ("C-REST", "addon-serie", "open-meteo", "Global", "P1", "F1", "Aire + polen (dominio europeo CAMS)"),
    6: ("C-REST", "addon-serie", "mar", "Global", "P2", "F3", "Mar por punto para ubicaciones costeras. ✅ addon mar: oleaje, mar de viento, mar de fondo, temperatura del agua, marea (pleamar y bajamar) y corriente, con valoración de playa y surf. ✅ 0.3.0: capas de oleaje (tus costas y 28 puntos de mar abierto) y de corrientes en el mapa"),
    7: ("C-GRID", "core-motor", "gfs-grids", "Global", "P2", "F3", "Fuente de referencia del motor de mallas: viento animado, nubes, CAPE"),
    8: ("C-GRID", "addon", "gefs-grids", "Global", "P3", "F8", "Ensemble en malla; pesado. Por punto ya lo da Open-Meteo Ensemble"),
    9: ("C-GRID", "addon", "modelos", "Global", "P2", "F3", "✅ Fase 2 P1 addon modelos: IFS 0,25° (CC BY 4.0) en malla, España con Canarias, +144 h; seis campos de superficie por rango de bytes"),
    10: ("C-GRID", "addon", "modelos", "Global", "P2", "F5b", "NUEVO: modelo IA AIFS; entraría como otro modelo del addon modelos (fase 2 P4)"),
    11: ("C-AUTH", "addon", "cds-era5", "Global", "P3", "F8", "Reanálisis en malla vía cola CDS; por punto basta Open-Meteo Archive"),
    12: ("C-AUTH", "addon", "cds-era5", "Global", "P3", "F8", "ERA5-Land en malla (humedad de suelo, sequía)"),
    13: ("C-AUTH", "aparcada", "-", "Global", "-", "-", "S2S: licencias variables; Open-Meteo Seasonal cubre lo básico"),
    14: ("C-GRID", "aparcada", "-", "Fuera", "-", "-", "HRRR solo EE. UU."),
    15: ("C-GRID", "aparcada", "-", "Fuera", "-", "-", "NAM solo Norteamérica"),
    16: ("C-GRID", "addon", "modelos", "EU", "P2", "F3", "✅ Fase 2 P1 addon modelos: ICON-EU 7 km (CC BY 4.0) en malla, Península y Baleares (sin Canarias), +120 h"),
    17: ("C-REST", "addon", "dwd-obs", "Fuera", "P3", "F8", "Alemania; usar vía Bright Sky"),
    18: ("C-REST", "addon", "nws", "Fuera", "P3", "F8", "EE. UU.: nivel global"),
    19: ("C-OGC", "addon", "eccc-geomet", "Fuera", "P3", "F8", "Canadá: nivel global"),
    20: ("C-REST", "addon", "met-norway", "Global", "P2", "F3", "Respaldo de previsión; User-Agent obligatorio"),
    21: ("C-REST", "addon", "meteostat", "Global", "P2", "F5b", "Histórico de estaciones (incl. AEMET) para entrenar la corrección MOS"),
    22: ("WEB", "aparcada", "-", "Global", "-", "-", "Ogimet: sin API garantizada"),
    23: ("C-REST", "aparcada", "-", "Fuera", "-", "-", "Synoptic: Norteamérica"),
    24: ("C-REST", "addon", "eu-nmhs", "EU", "P3", "F8", "SMHI (Suecia)"),
    25: ("C-OGC", "addon", "eu-nmhs", "EU", "P3", "F8", "FMI (Finlandia) WFS"),
    26: ("C-REST", "addon", "eu-nmhs", "EU", "P3", "F8", "KNMI: requiere key"),
    27: ("C-AUTH", "addon", "meteo-france", "EU", "P2", "F5b", "AROME bruto, radar y observación de Francia: frontera norte y Pirineo"),
    28: ("C-REST", "addon", "meteocat", "ES", "P2", "F5b", "XEMA: estaciones de Cataluña para verificación"),
    29: ("C-REST", "addon", "euskalmet", "ES", "P2", "F5b", "Estaciones del País Vasco"),
    30: ("C-REST", "addon", "meteogalicia", "ES", "P2", "F5b", "Estaciones y MeteoSIX de Galicia"),
    31: ("C-REST", "addon", "eu-nmhs", "EU", "P3", "F8", "MeteoSwiss"),
    32: ("C-REST", "addon", "eu-nmhs", "EU", "P3", "F8", "GeoSphere Austria"),
    33: ("C-REST", "addon", "eu-nmhs", "EU", "P3", "F8", "Met Office: key y plan gratuito limitado"),
    34: ("C-REST", "addon", "world-nmhs", "Fuera", "P3", "F8", "JMA Japón"),
    35: ("C-REST", "addon", "world-nmhs", "Fuera", "P3", "F8", "BOM Australia"),
    36: ("K-BUFR", "kit", "wis2", "Global", "P3", "F8", "Observaciones SYNOP mundiales en tiempo real por MQTT; requiere decodificar BUFR"),
    37: ("C-REST", "addon", "noaa-climate", "Global", "P3", "F8", "Climatología; token CDO"),
    38: ("C-REST", "addon", "noaa-climate", "Global", "P3", "F8", "ISD horario histórico; Meteostat lo cubre para España"),
    39: ("C-IMAGERY", "core-motor", "imagery-cdse", "Global", "P1", "F5b", "Descarga de productos Sentinel (OAuth2). Proveedor principal del archivo por AOI"),
    40: ("C-IMAGERY", "core-motor", "imagery-cdse", "Global", "P1", "F5b", "Búsqueda STAC de escenas por AOI y nubosidad"),
    41: ("C-AUTH", "addon", "openeo", "Global", "P3", "F8", "Procesado remoto con créditos limitados; solo si el NAS no da abasto"),
    42: ("C-OGC", "addon", "sentinel-hub", "Global", "P2", "F2", "Teselas Sentinel recientes en el mapa (color real, falso color, incendios); cuota PU"),
    43: ("C-IMAGERY", "addon", "imagery-cdse", "Global", "P1", "F5b", "SAR: inundaciones, barcos, cambios con nubes o de noche"),
    44: ("C-IMAGERY", "addon", "imagery-cdse", "Global", "P1", "F5b", "Óptico 10 m: cambios, NDVI, NBR, NDWI"),
    45: ("C-IMAGERY", "addon", "imagery-cdse", "Global", "P2", "F5b", "Temperatura del mar y de la superficie terrestre"),
    46: ("C-IMAGERY", "addon", "sentinel5p", "Global", "P2", "F5b", "NO2/SO2/CO: contaminación, penachos de incendios y volcanes (columna, no superficie)"),
    47: ("C-OGC", "addon-serie", "gibs", "Global", "P1", "F2", "Ya en el prototipo: Blue Marble, VIIRS, MODIS, Black Marble"),
    48: ("C-IMAGERY", "core-motor", "imagery-nasa", "Global", "P2", "F5b", "Búsqueda CMR (NASA)"),
    49: ("C-AUTH", "core-motor", "imagery-nasa", "Global", "P2", "F5b", "Earthdata Login (proveedor de credenciales del core)"),
    50: ("C-IMAGERY", "addon", "imagery-nasa", "Global", "P2", "F5b", "HLS: Landsat+Sentinel armonizados a 30 m, revisita ~2-3 días"),
    51: ("C-OGC", "addon-serie", "gibs", "Global", "P1", "F2", "MODIS vía GIBS"),
    52: ("C-OGC", "addon-serie", "gibs", "Global", "P1", "F2", "VIIRS vía GIBS (y luces nocturnas para apagones)"),
    53: ("C-OGC", "addon", "gibs", "Fuera", "P3", "F2", "GOES vía GIBS (Américas)"),
    54: ("C-AUTH", "addon", "eumetsat-datastore", "EU", "P1", "F3", "MTG Lightning Imager (rayos, incluido el mar) y FCI a resolución completa"),
    55: ("C-OGC", "addon-serie", "eumetview", "EU", "P1", "F2", "Verificado: mtg_fd:rgb_geocolour cada 10 min, sin tasas. ✅ Rayos MTG-LI (li_afa, 5 min), niebla y FRP como teselas sin cuenta"),
    56: ("C-IMAGERY", "addon", "imagery-landsat", "Global", "P2", "F5b", "Landsat 8/9: serie larga y térmico"),
    57: ("C-IMAGERY", "core-motor", "imagery-earthsearch", "Global", "P1", "F5b", "STAC de Sentinel-2 en COG sin cuenta (AWS): proveedor por defecto del archivo"),
    58: ("C-IMAGERY", "addon", "imagery-planetary", "Global", "P3", "F8", "Alternativa STAC"),
    59: ("C-AUTH", "addon", "gpm-imerg", "Global", "P2", "F3", "Lluvia estimada por satélite (útil sobre mar y África). ✅ Teselas de 30 min sin cuenta en el addon gibs; los datos en malla siguen necesitando Earthdata"),
    60: ("C-STATIC", "addon", "chirps", "Global", "P3", "F8", "Climatología de lluvia (cubre España)"),
    61: ("C-STATIC", "aparcada", "-", "Global", "-", "-", "PERSIANN: redundante con IMERG/CHIRPS"),
    62: ("C-STATIC", "addon", "worldcover", "Global", "P2", "F5b", "Uso del suelo 10 m: contexto de la detección de cambios"),
    63: ("C-IMAGERY", "addon", "clms", "EU", "P2", "F5b", "Copernicus Land: vegetación, agua, nieve en Europa"),
    64: ("C-STATIC", "addon", "jrc-water", "Global", "P3", "F8", "Agua superficial histórica"),
    65: ("C-OGC", "addon", "gfw", "Global", "P3", "F8", "Deforestación"),
    66: ("C-STATIC", "aparcada", "-", "Fuera", "-", "-", "3DEP solo EE. UU."),
    67: ("C-STATIC", "core-motor", "dem", "Global", "P2", "F6", "Copernicus DEM GLO-30: terreno offline y análisis (cuencas, visibilidad)"),
    68: ("C-STATIC", "aparcada", "-", "Global", "-", "-", "SRTM: superado por Copernicus DEM"),
    69: ("C-OGC", "addon", "nowcoast", "Fuera", "P3", "F8", "Radar MRMS de EE. UU. (gods-eye-view lo usa; nosotros usamos AEMET/OPERA)"),
    70: ("C-OGC", "addon", "nowcoast", "Fuera", "P3", "F8", "Satélite IR (Américas)"),
    71: ("C-OGC", "addon", "nowcoast", "Fuera", "P3", "F8", "Densidad de rayos (Américas)"),
    72: ("C-GRID", "aparcada", "-", "Fuera", "-", "-", "NEXRAD: EE. UU., procesado especializado"),
    73: ("C-GRID", "aparcada", "-", "Fuera", "-", "-", "MRMS: EE. UU."),
    74: ("C-CAP", "addon", "nws", "Fuera", "P3", "F8", "Avisos CAP de EE. UU."),
    75: ("C-EVENTS", "addon", "nhc", "Global", "P2", "F3", "Ciclones atlánticos con cono (algunos alcanzan Península/Canarias)"),
    76: ("C-STATIC", "addon", "ibtracs", "Global", "P3", "F8", "Histórico de ciclones"),
    77: ("C-CAP", "addon-serie", "meteoalarm", "EU", "P1", "F2", "Avisos oficiales de toda Europa"),
    78: ("C-EVENTS", "addon", "gdacs", "Global", "P2", "F5", "Catástrofes globales"),
    79: ("C-EVENTS", "addon", "eonet", "Global", "P2", "F5", "Eventos naturales NASA"),
    80: ("C-EVENTS", "addon", "firms", "Global", "P1", "F3", "S-NPP NRT termina 01-11-2026: usar NOAA-20/21. Un hotspot no es un incendio confirmado"),
    81: ("C-OGC", "addon", "nifc", "Fuera", "P3", "F8", "Perímetros de incendio de EE. UU."),
    82: ("WEB", "aparcada", "-", "Fuera", "-", "-", "InciWeb: sin API"),
    83: ("C-OGC", "addon", "incendios", "EU", "P1", "F3", "✅ addon incendios: FWI del día y áreas quemadas de la temporada en el mapa, e «incendio con viento hacia ti» con FIRMS y el viento previsto. Pendiente: FWI a 10 días y consulta puntual (la capa no admite GetFeatureInfo)"),
    84: ("C-EVENTS", "addon", "cems-rapid", "Global", "P2", "F5", "Mapas de daños por activación"),
    85: ("C-AUTH", "addon", "efas", "EU", "P2", "F5b", "Previsión de inundaciones europea: clave para DANAs"),
    86: ("C-AUTH", "addon", "glofas", "Global", "P2", "F3", "✅ Por punto vía Open-Meteo Flood (addon open-meteo, v0.10.0); en malla vía CDS"),
    87: ("C-EVENTS", "addon", "usgs-eq", "Global", "P2", "F5", "Terremotos globales (IGN para España)"),
    88: ("C-STATIC", "addon", "gvp", "Global", "P3", "F8", "Volcanes"),
    89: ("C-REST", "addon", "swpc", "Global", "P2", "F5", "Kp, auroras, viento solar (conector declarativo)"),
    90: ("C-REST", "addon", "nasa-donki", "Global", "P3", "F8", "CME y tormentas geomagnéticas (key api.nasa.gov)"),
    91: ("C-OGC", "aparcada", "-", "Fuera", "-", "-", "SPC: EE. UU."),
    92: ("C-AUTH", "addon", "copernicus-marine", "EU", "P2", "F3", "Usar productos IBI (Iberia-Biscay-Ireland) de alta resolución para España"),
    93: ("C-GRID", "addon", "copernicus-marine", "Global", "P2", "F3", "Corrientes, temperatura y nivel del mar en malla (animación)"),
    94: ("C-GRID", "addon", "copernicus-marine", "Global", "P2", "F3", "Oleaje en malla (animación)"),
    95: ("C-GRID", "addon", "ww3", "Global", "P2", "F3", "Oleaje NOAA (sin cuenta) como alternativa"),
    96: ("C-REST", "addon", "ndbc", "Global", "P3", "F8", "Boyas (sobre todo EE. UU.). ✅ addon ndbc: oleaje, viento y agua medidos (latest_obs.txt, dominio público), flecha al rumbo del oleaje; sin boyas españolas"),
    97: ("C-REST", "aparcada", "-", "Fuera", "-", "-", "Mareas de EE. UU."),
    98: ("C-STATIC", "addon", "noaa-climate", "Global", "P3", "F8", "Temperatura del mar histórica"),
    99: ("C-REST", "addon", "argo", "Global", "P3", "F8", "Perfiles oceánicos"),
    100: ("C-REST", "addon", "emodnet-physics", "EU", "P1", "F5b", "Boyas y mareógrafos europeos vía ERDDAP (incluye redes españolas)"),
    101: ("C-STATIC", "addon", "emodnet-bathymetry", "EU", "P2", "F6", "Batimetría europea de alta resolución (fondo marino en 3D)"),
    102: ("C-STATIC", "addon", "gebco", "Global", "P2", "F6", "Batimetría mundial"),
    103: ("C-STATIC", "aparcada", "-", "Global", "-", "-", "ETOPO: redundante con GEBCO + Copernicus DEM"),
    104: ("C-REST", "addon", "erddap-misc", "Fuera", "P3", "F8", "IOOS (ERDDAP)"),
    105: ("C-REST", "addon", "erddap-misc", "Global", "P3", "F8", "CoastWatch (ERDDAP)"),
    106: ("C-REST", "addon", "saih", "ES", "P1", "F5b", "✅ Fase 1 addon saih: SAIH Júcar (80 aforos con umbrales, 183 pluviómetros y 25 embalses cada 5 min, avisos de crecida a 50 km). Las demás confederaciones (Segura, Ebro, Guadalquivir, Tajo…) entran como adaptadores del mismo addon. Embalses MITECO aparte"),
    107: ("WEB", "aparcada", "-", "Global", "-", "-", "GRDC: sin API abierta"),
    108: ("C-AUTH", "addon", "glofas", "Global", "P2", "F3", "Duplicado de la fuente 86"),
    109: ("C-REST", "addon", "openaq", "Global", "P2", "F3", "Estaciones mundiales"),
    110: ("C-STATIC", "addon", "openaq", "Global", "P3", "F8", "Histórico masivo S3"),
    111: ("C-AUTH", "addon", "cams-ads", "EU", "P2", "F3", "Mallas de polvo/calima, aerosoles y polen (mapas animados)"),
    112: ("C-REST", "addon", "eea-airquality", "EU", "P1", "F3", "NUEVO: estaciones oficiales de la UE (incluye la red española); mejor que OpenAQ para España"),
    113: ("C-REST", "aparcada", "-", "Fuera", "-", "-", "AirNow: Norteamérica"),
    114: ("C-REST", "aparcada", "-", "Fuera", "-", "-", "EPA AQS: EE. UU."),
    115: ("C-OGC", "aparcada", "-", "Fuera", "-", "-", "AQHI: Canadá"),
    116: ("C-REST", "addon", "waqi", "Global", "P3", "F8", "AQI mundial (token)"),
    117: ("C-STATIC", "addon", "eea-climate", "EU", "P3", "F8", "Indicadores climáticos"),
    118: ("C-STATIC", "addon", "noaa-climate", "Global", "P3", "F8", "GHCN-Daily"),
    119: ("C-STATIC", "addon", "berkeley-earth", "Global", "P3", "F8", "Series de temperatura"),
    120: ("C-REST", "addon", "nasa-power", "Global", "P3", "F8", "Radiación y agroclima"),
    121: ("C-AUTH", "addon", "merra2", "Global", "P3", "F8", "Reanálisis de aerosoles"),
    122: ("C-AUTH", "addon", "c3s-seasonal", "Global", "P3", "F8", "Estacional en malla"),
    123: ("C-STREAM", "addon", "aisstream", "Global", "P1", "F4", "WebSocket persistente en el backend; bboxes de España"),
    124: ("K-MARINE-LOCAL", "kit", "signalk", "Local", "P3", "F9", "Off-grid: datos de tu propia embarcación"),
    125: ("K-MARINE-LOCAL", "kit", "marine-radar", "Local", "P3", "F9", "Radar físico Raymarine en LAN; nunca exponer a Internet"),
    126: ("K-MARINE-LOCAL", "kit", "marine-radar", "Local", "P3", "F9", "mayara: sidecar; verificar licencia (Exodus es PolyForm Noncommercial)"),
    127: ("K-MARINE-LOCAL", "kit", "signalk", "Local", "P3", "F9", "OpenPlotter (Raspberry Pi)"),
    128: ("K-MARINE-LOCAL", "kit", "signalk", "Local", "P3", "F9", "NMEA 2000 vía canboat"),
    129: ("C-REST", "addon", "gfw-fishing", "Global", "P3", "F8", "Actividad pesquera (registro, no comercial)"),
    130: ("C-STATIC", "aparcada", "-", "Fuera", "-", "-", "AIS histórico de EE. UU."),
    131: ("C-OGC", "addon", "emodnet-vessel-density", "EU", "P2", "F5b", "Densidad de tráfico marítimo: línea base para el detector de anomalías"),
    132: ("C-STATIC", "aparcada", "-", "Fuera", "-", "-", "Cartas náuticas de EE. UU."),
    133: ("C-AUTH", "addon", "opensky", "Global", "P3", "F8", "OAuth2; no comercial"),
    134: ("C-TRACKS", "addon-serie", "adsb-lol", "Global", "P1", "F4", "Fuente principal de aviones (marca militares; integridad GNSS)"),
    135: ("C-TRACKS", "addon", "airplanes-live", "Global", "P2", "F4", "Respaldo"),
    136: ("C-REST", "addon", "adsbdb", "Global", "P2", "F4", "Rutas y aeronave: SOLO caché temporal, prohibido copiar/almacenar rutas"),
    137: ("C-STATIC", "addon", "gnss-interference", "Global", "P2", "F5b", "Diario H3 de GPSJam como referencia; cálculo propio en tiempo real desde ADS-B"),
    138: ("C-TRACKS", "addon-serie", "celestrak", "Global", "P1", "F4", "Satélites (propagación SGP4 en navegador)"),
    139: ("C-REST", "addon", "espacio", "Global", "P3", "F8", "✅ addon espacio: próximos lanzamientos (cada 2 h, límite de 15 peticiones/h) y auroras visibles con OVATION"),
    140: ("C-REST", "addon", "satnogs", "Global", "P3", "F9", "Frecuencias y observaciones para el SDR futuro"),
    141: ("C-OGC", "addon", "openaip", "Global", "P2", "F4", "Espacio aéreo y aeródromos fuera de España (ENAIRE dentro)"),
    142: ("C-REST", "addon", "city-info", "Global", "P2", "F5", "Servicios cercanos de la ficha de ciudad (city-info), en caché 30 días"),
    143: ("C-OGC", "addon-serie", "openfreemap", "Global", "P1", "F2", "Mapa base 2D (ya en el prototipo)"),
    144: ("C-STATIC", "addon", "overture", "Global", "P2", "F6", "Edificios en 3D sin Google (y offline) para Cesium"),
    145: ("C-STATIC", "core-motor", "natural-earth", "Global", "P1", "F2", "Fronteras y costas incluidas en el core (dominio público, funciona offline)"),
    146: ("C-OGC", "descartada", "-", "Global", "-", "-", "Esri World Imagery: términos restrictivos; usamos Sentinel-2 cloudless, PNOA y GIBS"),
    147: ("C-LAYER3D", "addon", "cesium-google3d", "Global", "P1", "F2", "Ciudades 3D fotorrealistas (token ion; personal no comercial)"),
    148: ("C-REST", "addon", "street-level", "Global", "P3", "F8", "Mapillary (token)"),
    149: ("C-IMAGERY", "addon", "street-level", "Global", "P3", "F8", "Panoramax (STAC federado)"),
    150: ("C-REST", "addon", "street-level", "Global", "P3", "F8", "KartaView"),
    151: ("C-REST", "addon", "geocoding", "Global", "P2", "F5", "Photon (búsqueda); el core define la interfaz de geocodificación"),
    152: ("C-REST", "addon", "geocoding", "Global", "P2", "F5", "Nominatim (inversa, máx. 1 petición/s)"),
    153: ("C-REST", "addon", "routing", "Global", "P3", "F9", "OSRM: autoalojado con extracto de España para off-grid"),
    154: ("C-LAYER3D", "addon-serie", "terrain-reearth", "Global", "P1", "F2", "NUEVO: terreno 3D sin cuenta (CC BY 4.0) para Cesium"),
    155: ("C-REST", "addon", "radio-browser", "Global", "P3", "F9", "Radio local en emergencias"),
    156: ("C-EVENTS", "addon", "gdelt", "Global", "P2", "F5b", "NUEVO: noticias geolocalizadas para contextualizar catástrofes y anomalías"),
    157: ("C-CAP", "addon", "news-rss", "Global", "P3", "F8", "Titulares RSS (personal)"),
    158: ("C-OGC", "addon", "tomtom-traffic", "Global", "P3", "F8", "Flujo de tráfico (key, cuota)"),
    159: ("K-TRANSIT", "kit", "transit", "Global", "P3", "F8", "GBFS genérico"),
    160: ("K-TRANSIT", "kit", "transit", "Global", "P3", "F8", "GTFS-Realtime genérico"),
    161: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Londres"),
    162: ("C-CAMERA", "addon", "cameras-es", "ES", "P2", "F5", "Cataluña (SCT): cámaras de carretera"),
    163: ("C-CAMERA", "addon", "cameras-eu", "EU", "P3", "F8", "Finlandia: cámaras meteorológicas viales (CC BY 4.0)"),
    164: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Ontario"),
    165: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "British Columbia"),
    166: ("C-CAMERA", "descartada", "-", "Fuera", "-", "-", "NYC: requiere acuerdo"),
    167: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Washington"),
    168: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Texas"),
    169: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Florida: solo uso personal"),
    170: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Delaware (HLS): confirmar permiso"),
    171: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "NSW Australia"),
    172: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Calgary"),
    173: ("C-CAMERA", "addon", "cameras-world", "Fuera", "P3", "F8", "Toronto"),
    174: ("C-CAMERA", "addon", "cameras-eu", "EU", "P3", "F8", "Tallin"),
    175: ("C-CAMERA", "addon", "cameras-eu", "EU", "P3", "F8", "Estonia (DATEX2)"),
    176: ("C-CAMERA", "addon", "cameras-eu", "EU", "P3", "F8", "Noruega (NLOD)"),
    177: ("C-CAMERA", "descartada", "-", "EU", "-", "-", "Lituania: licencia sin confirmar; desactivado en gods-eye-view"),
    178: ("K-TRANSIT", "kit", "transit", "Fuera", "P3", "F8", "Boston"),
    179: ("K-TRANSIT", "kit", "transit", "EU", "P3", "F8", "Noruega"),
    180: ("C-STREAM", "kit", "transit", "EU", "P3", "F8", "Helsinki (MQTT)"),
    181: ("K-TRANSIT", "kit", "transit", "Fuera", "P3", "F8", "Queensland"),
    182: ("K-TRANSIT", "kit", "transit", "EU", "P3", "F8", "Países Bajos"),
    183: ("K-TRANSIT", "kit", "transit", "ES", "P3", "F8", "Bicing Barcelona"),
    184: ("K-TRANSIT", "kit", "transit", "ES", "P3", "F8", "BiciMAD Madrid"),
    185: ("K-TRANSIT", "kit", "transit", "ES", "P3", "F8", "Valenbisi y Sevici"),
}

# Fuentes españolas/europeas clave que el kit NO incluye (ya en el b/)
FALTAN = [
    ("AEMET radar, rayos y avisos CAP", "C-REST/C-CAP", "aemet", "ES", "P1", "F3"),
    ("EUMETNET OPERA radar europeo", "C-GRID", "opera-radar", "EU", "P2", "F3"),
    ("EMSC Seismic Portal (sismos europeos y mediterráneos, FDSN)", "C-EVENTS", "emsc-eq", "EU", "P1", "F5"),
    ("IGN terremotos, volcanes de Canarias y tsunamis", "C-EVENTS", "ign-sismos", "ES", "P1", "F5"),
    ("IGN/CNIG PNOA y PNOA histórico (ortofotos)", "C-OGC", "basemaps", "ES", "P1", "F2"),
    ("ENAIRE NOTAM geoespaciales y zonas UAS", "C-OGC", "enaire", "ES", "P1", "F5b"),
    ("NAVAREA III / Avisos a los Navegantes (IHM)", "C-REST", "navarea", "ES", "P2", "F5b"),
    ("Puertos del Estado PORTUS (boyas, mareógrafos, oleaje)", "C-REST", "portus", "ES", "P1", "F5b"),
    ("DGT DATEX II v3: incidencias (cortes, inundaciones, accidentes)", "C-EVENTS", "carreteras", "ES", "P1", "F5"),
    ("Cámaras de tráfico de la DGT", "C-CAMERA", "camaras", "ES", "P1", "F5"),
    ("Webcams con enlace de Turisme Comunitat Valenciana (63 de puertos, playas y ciudades)", "C-STATIC", "camaras", "ES", "P2", "F5"),
    ("Webcams de vista pública de OpenStreetMap (82 en España, ODbL, solo enlace)", "C-STATIC", "camaras", "ES", "P2", "F5"),
    ("Webcams con enlace de Cantur, Gobierno de Cantabria (6 de montaña)", "C-STATIC", "camaras", "ES", "P2", "F5"),
    ("Webcams con enlace de Cantur, Gobierno de Cantabria (6 de montaña)", "C-STATIC", "camaras", "ES", "P2", "F5"),
    ("AVAMET meteoXarxa: 337 estaciones con webcam, solo enlaces (CC BY-NC-ND: sin copiar lecturas)", "C-STATIC", "camaras", "ES", "P2", "F5"),
    ("MITECO embalses (boletín hidrológico, BD-Embalses semanal desde 1988)", "C-REST", "embalses", "ES", "P2", "F5b"),
    ("SNCZI zonas inundables (MITECO, láminas de 10, 100 y 500 años y ARPSI)", "C-OGC", "inundables", "ES", "P1", "F5b"),
    ("Calor y frío anómalos: previsión frente a la climatología 1991-2020 de ERA5 (cálculo local)", "-", "extremos", "Global", "P2", "F5"),
    ("Calidad del aire (modelo CAMS vía Open-Meteo): capa de puntos del mapa con el índice europeo", "-", "aire", "Global", "P1", "F5"),
    ("CAMS Europa: malla de calidad del aire del Atmosphere Data Store (pide key gratuita; preparado, sin descarga)", "C-GRIB", "cams", "Europa", "P2", "F5b"),
    ("MeshCore: nodos de la red de radio en España (map.meshcore.io; completo en local, limitado en Pages)", "C-REST", "meshcore", "ES", "P3", "F5"),
    ("Emisores de FM local y municipal del Ministerio (ficheros por comunidad con coordenadas, potencia y frecuencias)", "C-STATIC", "fm-emisores", "ES", "P3", "F5"),
    ("Otea Plus: tiempo ahora y 3 días de 152 ciudades de Europa (y 302 del Mundo, opcional) con el aviso de su país (Open-Meteo, Meteoalarm, Natural Earth); solo para uso en local", "C-REST", "europa_plus", "EU", "P2", "F5"),
    ("Lluvia en los próximos minutos (Open-Meteo minutely_15)", "C-REST", "nowcast", "Global", "P1", "F3"),
    ("Apagones: caída de la demanda de REE y cortes de Internet por provincia (IODA)", "C-REST", "apagones", "ES", "P2", "F5"),
    ("Relieve 3D: teselas de altura Terrarium (AWS Open Data)", "C-STATIC", "terrain", "Global", "P1", "F2"),
    ("Aeropuertos de España (OurAirports) con METAR de NOAA Aviation Weather: viento, visibilidad y categoría VFR/IFR", "C-REST", "aeropuertos", "ES", "P1", "F5"),
    ("Bicis compartidas: 16 ciudades de España (BiciMAD, Bicing, Valenbisi, Sevici…) vía CityBikes", "C-REST", "bicis", "ES", "P2", "F5"),
    ("Barcos en vivo (AIS) vía AISStream: WebSocket con clave gratuita; ventanas de escucha cada minuto", "C-STREAM", "ais", "ES", "P1", "F4"),
    ("Tsunamis: boletines de los centros de alerta de NOAA (Honolulu y Alaska); amenaza real como evento", "C-EVENTS", "tsunamis", "Global", "P1", "F5"),
    ("Volcanes: informe semanal de actividad de Smithsonian GVP y USGS (RSS con posición y resumen)", "C-EVENTS", "volcanes", "Global", "P2", "F5"),
    ("MeteoGalicia: observación horaria de ~155 estaciones de Galicia (JSON abierto, sin clave)", "C-REST", "meteogalicia", "ES", "P2", "F5"),
    ("OpenSky Network: vectores de estado de aviones (API anónima, 400 créditos/día), complemento de adsb.lol", "C-REST", "opensky", "ES", "P2", "F5"),
    ("REE REData (demanda, mix, precios)", "C-REST", "ree", "ES", "P3", "F8"),
    ("EOX Sentinel-2 cloudless (mosaico base)", "C-OGC", "basemaps", "Global", "P1", "F2"),
    ("Esri World Imagery y nombres/fronteras de Esri (mapa base nítido hasta z19)", "C-OGC", "basemaps", "Global", "P1", "F2"),
    ("Ficha de ciudad: Nominatim, Wikidata, Wikipedia y servicios de OSM (Overpass)", "C-REST", "city-info", "Global", "P2", "F5"),
    ("Renfe / EMT / TMB GTFS-RT (transporte España) ⚠", "K-TRANSIT", "transit", "ES", "P3", "F8"),
    ("API para tus apps (addon de servicio, sin fuente externa)", "-", "app-api", "Local", "P1", "F7"),
    ("Perfiles de uso (addon de servicio, sin fuente externa): agrupa addons por tipo de uso", "-", "perfiles", "Local", "P1", "F7"),
    ("Astronomía local: Sol, Luna, crepúsculos y pasos de satélites (skyfield + JPL DE421)", "-", "astro", "Global", "P1", "F1"),
    ("Vigilancia aérea: emergencias, interferencia GPS, militares y vuelos bajos (análisis de ADS-B)", "-", "air-watch", "ES", "P2", "F4"),
    ("RainViewer: radar mundial animado (capa por fotogramas)", "C-OGC", "rainviewer", "Global", "P2", "F3"),
    ("NOAA SWPC: escalas G, S y R (ahora y previsión de 3 días)", "C-REST", "swpc-scales", "Global", "P2", "F5"),
    ("Nieve en estaciones de esquí: Open-Meteo en cota base y cima, con calidad estimada (48 estaciones)", "C-REST", "nieve", "EU", "P2", "F3"),
    ("Mareografos", "C-REST", "mareografos", "Global", "P3", "-"),
    ("Trenes de Renfe en vivo: posición, retrasos y cancelaciones (GTFS-RT abierto, CC BY 4.0); opcional: trayecto, vía y material de los visores web de Renfe", "C-TRACKS", "trenes",
     "ES", "P2", "F5"),
    ("Perfiles", "C-REST", "perfiles", "Global", "P3", "-"),
]


def main() -> None:
    src = json.loads((ROOT / "kit185_original.json").read_text(encoding="utf-8"))
    assert len(src) == 185 and set(C) == set(range(1, 186)), "clasificación incompleta"
    rows = []
    for i, item in enumerate(src, 1):
        motor, entrega, plugin, region, prio, fase, notas = C[i]
        rows.append({
            "n": i, "fuente": item["Fuente"], "categoria_kit": item["Categoria"], "cobertura": item["Cobertura"],
            "datos": item["Datos"], "acceso": item["Modalidad"], "credenciales": item["Credenciales"],
            "condiciones": item["Condiciones"], "relacion_repos": item["Relacion_repos"],
            "documentacion": item["Documentacion"],
            "motor": motor, "entrega": entrega, "plugin": plugin, "region": region,
            "prioridad": prio, "fase": fase, "notas": notas,
        })
    out = {"motores": MOTORES, "fuentes": rows,
           "faltan_en_kit": [dict(zip(("fuente", "motor", "plugin", "region", "prioridad", "fase"), f, strict=True))
                             for f in FALTAN]}
    (ROOT / "fuentes_dash.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    with (ROOT / "fuentes_dash.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter=";")
        w.writeheader()
        w.writerows(rows)

    def show(title, counter):
        print(f"\n{title}")
        for k, v in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  {v:4d}  {k}")

    show("Entrega", Counter(r["entrega"] for r in rows))
    show("Motor", Counter(r["motor"] for r in rows))
    show("Prioridad", Counter(r["prioridad"] for r in rows))
    show("Región", Counter(r["region"] for r in rows))
    activos = [r for r in rows if r["entrega"] not in ("aparcada", "descartada")]
    show("Plugins distintos (activos)", Counter({"total": len({r['plugin'] for r in activos})}))
    show("P1 por plugin", Counter(r["plugin"] for r in rows if r["prioridad"] == "P1"))


if __name__ == "__main__":
    main()

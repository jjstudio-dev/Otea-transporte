"""Modelos disponibles: direcciones, pasadas, pasos y conversión de cada campo (sin E/S).

Verificado el 22-10-2026:
- ICON-EU (DWD, CC BY 4.0): un fichero GRIB2 con bzip2 por campo y paso en
  `opendata.dwd.de/weather/nwp/icon-eu/grib/<HH>/<campo>/`. Malla 0,0625° (~7 km) desde 29,5° N: sin Canarias.
  Las pasadas 00/06/12/18 llegan a +120 h (horaria hasta +78 h, después cada 3 h); las intermedias, a +30 h.
- ECMWF IFS (CC BY 4.0): un GRIB2 por paso con todos los campos y un índice JSON con el desplazamiento de cada
  uno en `data.ecmwf.int/forecasts/<día>/<HH>z/ifs/0p25/oper/`; se piden solo los campos útiles por rango.
  Malla 0,25° (~25 km) global. Las pasadas 00/12 (`oper`) llegan a +144 h cada 3 h.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta

# Variables canónicas: unidad y nombre visible. Las unidades siguen al resto de Otea (°C, mm, %, hPa, m/s).
VARIABLES = {
    "temperature_2m": ("°C", "Temperatura a 2 m"),
    "precipitation": ("mm/h", "Lluvia"),
    "cloud_cover": ("%", "Nubosidad total"),
    "pressure_msl": ("hPa", "Presión a nivel del mar"),
    "wind_speed_10m": ("m/s", "Viento a 10 m"),
    "wind_u_10m": ("m/s", "Viento a 10 m (componente oeste-este)"),
    "wind_v_10m": ("m/s", "Viento a 10 m (componente sur-norte)"),
    "vmax_10m": ("m/s", "Racha máxima a 10 m"),
    "cape_ml": ("J/kg", "CAPE (capa mezclada)"),
    "hzerocl": ("m", "Altura de la isoterma de 0 °C"),
    "snowlmt": ("m", "Cota de nieve"),
}


@dataclass(frozen=True)
class Campo:
    clave: str          # nombre del campo en la fuente (carpeta en ICON-EU, `param` en ECMWF)
    short_name: str     # shortName de eccodes en el mensaje
    rol: str            # variable canónica; `precipitation_acc` es la lluvia acumulada (se pasa a mm/h)
    factor: float = 1.0
    offset: float = 0.0


@dataclass(frozen=True)
class Modelo:
    id: str
    nombre: str
    resolucion_km: float
    bbox: tuple[float, float, float, float]      # recorte: oeste, sur, este, norte
    cobertura: str
    pasadas: tuple[int, ...]                      # horas UTC con pronóstico largo
    horizonte_h: int
    retraso_h: int                                # cuánto tarda en publicarse una pasada completa
    campos: tuple[Campo, ...]
    atribucion: str
    licencia_url: str
    ruta: str = "ifs"                             # carpeta de ECMWF: ifs (IFS) o aifs-single (AIFS)
    paso_h: int = 3                               # separación mínima entre pasos publicados

    def pasos(self, horas: int, cada_h: int) -> list[int]:
        horas = min(horas, self.horizonte_h)
        if self.id == "icon-eu":
            return [s for s in range(0, horas + 1, cada_h) if s <= 78 or s % 3 == 0]
        return list(range(0, horas + 1, self.paso_h))

    def candidatas(self, ahora: datetime, ciclos: set[int]) -> list[datetime]:
        """Pasadas que ya podrían estar completas, de la más reciente a la más antigua (como mucho 2 días)."""
        base = (ahora - timedelta(hours=self.retraso_h)).replace(minute=0, second=0, microsecond=0)
        horas = [h for h in self.pasadas if h in ciclos] or list(self.pasadas)
        return [base - timedelta(hours=k) for k in range(48) if (base - timedelta(hours=k)).hour in horas]


ICON_EU = Modelo(
    id="icon-eu", nombre="ICON-EU (DWD)", resolucion_km=7.0, bbox=(-10.5, 35.0, 5.0, 44.5),
    cobertura="Península, Baleares, Ceuta y Melilla (sin Canarias)", pasadas=(0, 6, 12, 18), horizonte_h=120,
    retraso_h=4,
    campos=(Campo("t_2m", "2t", "temperature_2m", offset=-273.15), Campo("tot_prec", "tp", "precipitation_acc"),
            Campo("u_10m", "10u", "wind_u_10m"), Campo("v_10m", "10v", "wind_v_10m"),
            Campo("clct", "CLCT", "cloud_cover"), Campo("pmsl", "prmsl", "pressure_msl", factor=0.01),
            Campo("vmax_10m", "max_i10fg", "vmax_10m"), Campo("cape_ml", "CAPE_ML", "cape_ml"),
            Campo("hzerocl", "HZEROCL", "hzerocl"), Campo("snowlmt", "SNOWLMT", "snowlmt")),
    atribucion="ICON-EU · Deutscher Wetterdienst (DWD), CC BY 4.0",
    licencia_url="https://www.dwd.de/DE/service/rechtliche_hinweise/rechtliche_hinweise_node.html")

ECMWF_IFS = Modelo(
    id="ecmwf-ifs", nombre="ECMWF IFS", resolucion_km=25.0, bbox=(-18.5, 27.0, 5.0, 44.5),
    cobertura="Toda España, Canarias incluidas", pasadas=(0, 12), horizonte_h=144, retraso_h=8,
    campos=(Campo("2t", "2t", "temperature_2m", offset=-273.15),
            Campo("tp", "tp", "precipitation_acc", factor=1000.0),
            Campo("10u", "10u", "wind_u_10m"), Campo("10v", "10v", "wind_v_10m"),
            Campo("tcc", "tcc", "cloud_cover", factor=100.0), Campo("msl", "msl", "pressure_msl", factor=0.01),
            Campo("10fg", "10fg", "vmax_10m")),
    atribucion="ECMWF IFS Open Data · European Centre for Medium-Range Weather Forecasts, CC BY 4.0",
    licencia_url="https://www.ecmwf.int/en/forecasts/datasets/open-data")

# AIFS (modelo de IA de ECMWF): mismos seis campos y mismo índice que IFS, pero solo cada 6 h y cuatro pasadas al día.
# Sin rachas ni CAPE. Verificado el 2026-10-27: pasadas 00 y 06 en `aifs-single/0p25/oper/`, pasos 0, 6, 12… (3 h: 404).
ECMWF_AIFS = Modelo(
    id="ecmwf-aifs", nombre="ECMWF AIFS (IA)", resolucion_km=25.0, bbox=(-18.5, 27.0, 5.0, 44.5),
    cobertura="Toda España, Canarias incluidas", pasadas=(0, 6, 12, 18), horizonte_h=360, retraso_h=8,
    campos=(Campo("2t", "2t", "temperature_2m", offset=-273.15),
            Campo("tp", "tp", "precipitation_acc", factor=1000.0),
            Campo("10u", "10u", "wind_u_10m"), Campo("10v", "10v", "wind_v_10m"),
            Campo("tcc", "tcc", "cloud_cover", factor=100.0), Campo("msl", "msl", "pressure_msl", factor=0.01)),
    atribucion="ECMWF AIFS Open Data · European Centre for Medium-Range Weather Forecasts, CC BY 4.0",
    licencia_url="https://www.ecmwf.int/en/forecasts/datasets/open-data", ruta="aifs-single", paso_h=6)

MODELOS = {m.id: m for m in (ICON_EU, ECMWF_IFS, ECMWF_AIFS)}


def ciclo_id(pasada: datetime) -> str:
    return pasada.strftime("%Y%m%d%H")


def icon_url(pasada: datetime, campo: str, paso: int) -> str:
    return (f"https://opendata.dwd.de/weather/nwp/icon-eu/grib/{pasada:%H}/{campo}/"
            f"icon-eu_europe_regular-lat-lon_single-level_{pasada:%Y%m%d%H}_{paso:03d}_{campo.upper()}.grib2.bz2")


def ecmwf_url(pasada: datetime, paso: int, ext: str, ruta: str = "ifs") -> str:
    return (f"https://data.ecmwf.int/forecasts/{pasada:%Y%m%d}/{pasada:%H}z/{ruta}/0p25/oper/"
            f"{pasada:%Y%m%d%H}0000-{paso}h-oper-fc.{ext}")


def ecmwf_rangos(indice: str, params: list[str]) -> dict[str, tuple[int, int]]:
    """Índice JSON por líneas de ECMWF → {param: (desplazamiento, longitud)} de los campos de superficie."""
    out: dict[str, tuple[int, int]] = {}
    for line in indice.splitlines():
        if not line.strip():
            continue
        e = json.loads(line)
        if e.get("param") in params and e.get("levtype") == "sfc" and "levelist" not in e:
            out.setdefault(e["param"], (int(e["_offset"]), int(e["_length"])))
    return out

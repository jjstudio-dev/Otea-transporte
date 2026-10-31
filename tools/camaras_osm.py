"""Genera plugins/camaras/data/osm_webcams.json: webcams de vista pública de España en OpenStreetMap (ODbL).

Una sola consulta a Overpass (`contact:webcam`, con el contacto en el User-Agent). Se descartan las cámaras de carretera
(las cubre el addon `camaras`), las IP sueltas y los duplicados. Solo se guardan hechos y el enlace: nunca imágenes.
Uso: python tools/camaras_osm.py
"""

import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins"))
from camaras.adapters.osm_webcams import from_osm  # noqa: E402

OUT = ROOT / "plugins" / "camaras" / "data" / "osm_webcams.json"
CONTACT = "https://github.com/jjstudio-dev/Otea"
QUERY = """[out:json][timeout:120];
area["ISO3166-1"="ES"][admin_level=2]->.es;
(nwr["contact:webcam"](area.es););
out center tags qt;"""


def main() -> int:
    headers = {"User-Agent": f"Otea/0.11 (directorio de webcams; contacto: {CONTACT})"}
    resp = httpx.post("https://overpass-api.de/api/interpreter", data={"data": QUERY}, headers=headers, timeout=170)
    resp.raise_for_status()
    elements = resp.json()["elements"]
    cams = from_osm(elements)
    with httpx.Client(headers=headers, timeout=30) as http:
        for cam in cams:        # municipio y provincia de cada cámara (1 petición por segundo)
            time.sleep(1.0)
            try:
                addr = http.get("https://nominatim.openstreetmap.org/reverse", params={
                    "lat": cam["lat"], "lon": cam["lon"], "zoom": 10, "format": "jsonv2"}).json().get("address", {})
            except (httpx.HTTPError, ValueError):
                continue
            town = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality")
            cam["province"] = addr.get("province") or addr.get("state")
            if town and cam["name"].startswith("Webcam ("):
                cam["name"] = f"Webcam en {town} ({cam['host']})"
    OUT.write_text(json.dumps({"source": "OpenStreetMap", "url": "https://www.openstreetmap.org/copyright",
                               "license": "ODbL 1.0", "generated": time.strftime("%Y-%m-%d"), "count": len(cams),
                               "cameras": cams}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(elements)} elementos con webcam, {len(cams)} guardadas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

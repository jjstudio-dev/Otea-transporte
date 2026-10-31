"""Genera plugins/camaras/data/avamet.json: directorio de estaciones de meteoXarxa (AVAMET) con webcam.

Lee la página de webcams (una petición) y la ficha de cada estación para sacar sus coordenadas (una por segundo,
con el contacto en el User-Agent). Solo guarda hechos del directorio, nunca lecturas ni imágenes.
Uso: python tools/camaras_avamet.py [--solo-nuevas]
"""

import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins"))
from camaras.adapters.avamet import SITE, parse_directory, parse_station_page, station_url  # noqa: E402

OUT = ROOT / "plugins" / "camaras" / "data" / "avamet.json"
CONTACT = "https://github.com/jjstudio-dev/Otea"
PAUSE_S = 1.0


def main() -> int:
    known = {s["id"]: s for s in json.loads(OUT.read_text(encoding="utf-8"))["stations"]} if OUT.exists() else {}
    headers = {"User-Agent": f"Otea/0.11 (directorio de estaciones; contacto: {CONTACT})"}
    with httpx.Client(headers=headers, timeout=40, follow_redirects=True) as http:
        listing = parse_directory(http.get(f"{SITE}/mxo-webcams.php").raise_for_status().text)
        print(f"{len(listing)} estaciones con webcam")
        stations, failed = [], []
        for i, st in enumerate(listing, 1):
            prev = known.get(st["id"])
            if prev and "--solo-nuevas" in sys.argv:
                stations.append({**prev, **st})
                continue
            time.sleep(PAUSE_S)
            try:
                loc = parse_station_page(http.get(station_url(st["id"])).raise_for_status().text)
            except httpx.HTTPError as exc:
                loc, _ = None, failed.append(f"{st['id']}: {exc}")
            if not loc:
                failed.append(f"{st['id']}: sin coordenadas")
                continue
            stations.append({**st, "lat": loc["lat"], "lon": loc["lon"], "altitude_m": loc["altitude_m"] or st["altitude_m"]})
            if i % 25 == 0:
                print(f"  {i}/{len(listing)}")
    stations.sort(key=lambda s: s["id"])
    OUT.write_text(json.dumps({"source": "AVAMET meteoXarxa", "url": f"{SITE}/mxo-webcams.php",
                               "generated": time.strftime("%Y-%m-%d"), "count": len(stations), "stations": stations},
                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(stations)} escritas, {len(failed)} fallidas")
    for line in failed:
        print("  ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

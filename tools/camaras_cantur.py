"""Genera plugins/camaras/data/cantur.json: webcams de Cantur (Cantabria), solo enlaces.

Lee la lista de https://cantur.com/webcams/, el título de cada página y geolocaliza el nombre con Nominatim (1 petición
por segundo, con contacto en el User-Agent). Nunca guarda imágenes ni vídeo.
Uso: python tools/camaras_cantur.py
"""

import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins"))
from camaras.adapters.cantur import parse_listing, parse_title  # noqa: E402

OUT = ROOT / "plugins" / "camaras" / "data" / "cantur.json"
CONTACT = "https://github.com/jjstudio-dev/Otea"
SITE = "https://cantur.com"
# Nominatim no conoce «Sierra del Híjar»: es la zona alta de la estación de Alto Campoo (a mano, aproximado)
MANUAL = {"sierra-del-hijar": (43.03, -4.38)}


def main() -> int:
    headers = {"User-Agent": f"Otea/0.11 (directorio de webcams; contacto: {CONTACT})"}
    cams, failed = [], []
    with httpx.Client(headers=headers, timeout=40, follow_redirects=True) as http:
        slugs = parse_listing(http.get(f"{SITE}/webcams/").raise_for_status().text)
        print(f"{len(slugs)} webcams")
        for slug in slugs:
            time.sleep(1.0)
            url = f"{SITE}/webcam/{slug}/"
            title = parse_title(http.get(url).raise_for_status().content.decode("utf-8", "replace")) or slug
            name = title.removeprefix("Celia Barquín ")      # el golf de Abra del Pas lleva el nombre de una deportista
            if slug in MANUAL:
                cams.append({"id": f"cantur-{slug}", "name": title, "lat": MANUAL[slug][0], "lon": MANUAL[slug][1],
                             "url": url, "found": "a mano"})
                continue
            time.sleep(1.0)
            hit = http.get("https://nominatim.openstreetmap.org/search", params={
                "q": f"{name}, Cantabria, España", "format": "jsonv2", "limit": 1, "countrycodes": "es"}).json()
            if not hit:
                failed.append(f"{slug}: sin coordenadas para «{name}»")
                continue
            cams.append({"id": f"cantur-{slug}", "name": title, "lat": round(float(hit[0]["lat"]), 4),
                         "lon": round(float(hit[0]["lon"]), 4), "url": url, "found": hit[0].get("display_name")})
    OUT.write_text(json.dumps({"source": "Cantur", "url": f"{SITE}/webcams/", "generated": time.strftime("%Y-%m-%d"),
                               "count": len(cams), "cameras": cams}, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8", newline="\n")
    print(f"{len(cams)} escritas, {len(failed)} fallidas")
    for line in failed:
        print("  ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

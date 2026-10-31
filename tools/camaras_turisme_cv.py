"""Genera plugins/camaras/data/turisme_cv.json: webcams de Turisme Comunitat Valenciana (solo enlaces).

Lee el sitemap y, de la ficha de cada webcam, su título y su posición real (`coordX`/`coordY`). Si una ficha no la
trae, geolocaliza el municipio con Nominatim (1 petición por segundo, con contacto en el User-Agent) y la marca `approx`. Solo guarda hechos del directorio y la URL de su ficha: nunca imágenes ni vídeo.
Uso: python tools/camaras_turisme_cv.py
"""

import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins"))
from camaras.adapters.turisme_cv import kind_of, parse_coords, parse_sitemap, parse_title  # noqa: E402

OUT = ROOT / "plugins" / "camaras" / "data" / "turisme_cv.json"
CONTACT = "https://github.com/jjstudio-dev/Otea"
SITE = "https://www.comunitatvalenciana.com"
TOWNS = {"callosa-den-sarria": "Callosa d'en Sarrià", "lalfas-del-pi": "l'Alfàs del Pi",
         "canet-den-berenguer": "Canet d'en Berenguer"}      # el apóstrofo del slug se pierde
PROVINCES = {"alacant-alicante": "Alicante", "castello-castellon": "Castellón", "valencia": "Valencia"}


def main() -> int:
    headers = {"User-Agent": f"Otea/0.11 (directorio de webcams; contacto: {CONTACT})"}
    cams, failed, geo = [], [], {}
    with httpx.Client(headers=headers, timeout=40, follow_redirects=True) as http:
        urls = parse_sitemap("".join(http.get(f"{SITE}/sitemap.xml?page={p}").text for p in range(9)))
        print(f"{len(urls)} webcams en el sitemap")
        for url in urls:
            time.sleep(1.0)
            try:
                page = http.get(url).raise_for_status().content.decode("utf-8", "replace")
            except httpx.HTTPError as exc:
                failed.append(f"{url}: {exc}")
                continue
            title, exact = parse_title(page), parse_coords(page)
            prov, town = url.split("/es/")[1].split("/")[:2]
            slug = url.rsplit("/", 1)[1]
            if exact:
                cams.append({"id": f"cv-{slug}", "name": title, "kind": kind_of(slug, title), "province": PROVINCES[prov],
                             "lat": exact[0], "lon": exact[1], "approx": False, "url": url})
                continue
            if town not in geo:
                time.sleep(1.0)
                q = f"{TOWNS.get(town, town.replace('-', ' '))}, {PROVINCES[prov]}, España"
                hit = http.get("https://nominatim.openstreetmap.org/search",
                               params={"q": q, "format": "jsonv2", "limit": 1, "countrycodes": "es"}).json()
                geo[town] = (round(float(hit[0]["lat"]), 4), round(float(hit[0]["lon"]), 4)) if hit else None
            if not geo[town]:
                failed.append(f"{url}: sin coordenadas")
                continue
            cams.append({"id": f"cv-{slug}", "name": title, "kind": kind_of(slug, title), "province": PROVINCES[prov],
                         "lat": geo[town][0], "lon": geo[town][1], "approx": True, "url": url})
    cams.sort(key=lambda c: c["id"])
    OUT.write_text(json.dumps({"source": "Turisme Comunitat Valenciana", "url": f"{SITE}/es/webcams",
                               "generated": time.strftime("%Y-%m-%d"), "count": len(cams), "cameras": cams},
                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(cams)} escritas, {len(failed)} fallidas")
    for line in failed:
        print("  ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

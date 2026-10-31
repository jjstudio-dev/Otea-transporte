"""Genera plugins/fm_emisores/data/emisores.json: emisores de FM local y municipal del Ministerio (con coordenadas).

Lee las páginas fm-local y fm-municipal de digital.gob.es, descarga cada .xls que enlazan (los nombres no siguen un
patrón: se toman de la página) y los junta por emplazamiento. Necesita xlrd (`pip install -e .[tools]`).
Uso: python tools/fm_directorio.py
"""

import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins"))
from fm_emisores.normalize import group_sites, parse_sheet  # noqa: E402

try:
    import xlrd
except ImportError:
    raise SystemExit("Falta xlrd: pip install xlrd (o pip install -e .[tools])") from None

BASE = "https://digital.gob.es"
PAGE = (BASE + "/telecomunicaciones-infraestructuras-digitales/areas-interes/espectro-radioelectrico/"
        "servicio-radiodifusion-sonora-tv/estaciones-radiodifusion-fm/")
PAGES = {"local": PAGE + "fm-local", "municipal": PAGE + "fm-municipal"}
OUT = ROOT / "plugins" / "fm_emisores" / "data" / "emisores.json"
CONTACT = "https://github.com/jjstudio-dev/Otea"


def main() -> int:
    headers = {"User-Agent": f"Otea/0.11 (directorio FM; contacto: {CONTACT})"}
    rows, files, dropped = [], [], 0
    with httpx.Client(headers=headers, timeout=60, follow_redirects=True) as http:
        for kind, url in PAGES.items():
            html = http.get(url).raise_for_status().text
            links = sorted(set(re.findall(r'href="([^"]+\.xls)"', html, re.I)))
            print(f"{kind}: {len(links)} ficheros")
            for link in links:
                full = link if link.startswith("http") else BASE + link
                time.sleep(0.5)
                book = xlrd.open_workbook(file_contents=http.get(full).raise_for_status().content)
                sheet = book.sheet_by_index(0)
                got, bad = parse_sheet([sheet.row_values(i) for i in range(sheet.nrows)])
                rows += got
                dropped += bad
                files.append({"kind": kind, "url": full, "rows": len(got), "title": str(sheet.cell_value(0, 0)).strip()})
    sites = group_sites(rows)
    OUT.write_text(json.dumps({"source": "Ministerio para la Transformación Digital y de la Función Pública", "url": PAGE,
                               "generated": time.strftime("%Y-%m-%d"), "count": len(sites), "rows": len(rows),
                               "dropped_rows": dropped, "files": files, "sites": sites},
                              ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(sites)} emplazamientos, {len(rows)} frecuencias, {dropped} filas descartadas por coordenadas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Capturas comparables del mapa: mismos encuadres, tamaños y capas antes y después de un cambio.

Requisitos: los de tools/ui_check.py (Playwright + Chromium). Con el servidor en marcha:
    python tools/map_shots.py <carpeta> [--v1] [--solo mundo,madrid] [--anchos 1440,390] [--vistas 3d,2d]
Encuadres: mundo, peninsula, canarias y madrid (ciudad), en 2D y 3D, a 1440 y 390 px. Por defecto, la V2.
Además de la imagen, apunta los problemas de cada vista (errores JS, consola, peticiones fallidas, desbordes y
controles fuera de la pantalla) en <carpeta>/informe.txt. Otro servidor: DT_BASE_URL=http://127.0.0.1:8001
"""
import argparse
import asyncio
import os
from pathlib import Path

from playwright.async_api import async_playwright

BASE = os.environ.get("DT_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
VIEWS = {"mundo": (30, 0, 1.6), "peninsula": (40.0, -3.7, 5.4), "canarias": (28.4, -15.8, 7.2),
         "madrid": (40.4168, -3.7038, 12.5)}
HEIGHT = {1440: 900, 390: 844}
# Controles que no pueden quedar fuera de la pantalla
CONTROLS = "#controls, #info, #attrib, #viewSeg, #mapTools"
OFFSCREEN = """(sel) => [...document.querySelectorAll(sel)].filter((e) => e.offsetParent !== null).map((e) => {
  const r = e.getBoundingClientRect();
  return r.right > innerWidth + 1 || r.bottom > innerHeight + 1 || r.left < -1 || r.top < -1 ? e.id || e.className : null;
}).filter(Boolean)"""


def watch(page, problems: list[str]) -> None:
    page.on("pageerror", lambda e: problems.append(f"JS: {e}"))
    page.on("console", lambda m: m.type in ("error", "warning") and problems.append(f"console.{m.type}: {m.text[:200]}"))
    page.on("requestfailed", lambda r: problems.append(f"FAILED {r.url[:120]} {r.failure}"))
    page.on("response", lambda r: r.status >= 400 and problems.append(f"HTTP {r.status} {r.url[:120]}"))


async def main(out: Path, page_path: str, only: list[str], widths: list[int], engines: list[str]) -> int:
    lines, total = [], 0
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                                               "--ignore-gpu-blocklist"])
        for width in widths:
            ctx = await browser.new_context(viewport={"width": width, "height": HEIGHT.get(width, 900)}, color_scheme="dark",
                                            is_mobile=width < 600, has_touch=width < 600)
            for engine in engines:
                for name in only:
                    lat, lon, zoom = VIEWS[name]
                    page = await ctx.new_page()
                    problems: list[str] = []
                    watch(page, problems)
                    await page.goto(f"{BASE}{page_path}#{lat},{lon},{zoom};v={engine}")
                    await page.wait_for_timeout(16000 if engine == "3d" else 9000)
                    overflow = await page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                    if overflow > 1:
                        problems.append(f"desborda {overflow} px a lo ancho")
                    for el in await page.evaluate(OFFSCREEN, CONTROLS):
                        problems.append(f"fuera de la pantalla: {el}")
                    shot = out / f"{name}-{engine}-{width}.png"
                    await page.screenshot(path=str(shot))
                    total += len(problems)
                    lines.append(f"== {shot.name}: {len(problems)} problemas")
                    lines += [f"    {pr}" for pr in problems[:20]]
                    print(lines[-1 - min(len(problems), 20)])
                    await page.close()
            await ctx.close()
        await browser.close()
    (out / "informe.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{total} problemas en total; informe en {out / 'informe.txt'}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("carpeta", type=Path)
    ap.add_argument("--v1", action="store_true", help="la vista clásica (/mapa.html) en lugar de la V2")
    ap.add_argument("--solo", default=",".join(VIEWS))
    ap.add_argument("--anchos", default="1440,390")
    ap.add_argument("--vistas", default="3d,2d")
    a = ap.parse_args()
    a.carpeta.mkdir(parents=True, exist_ok=True)
    raise SystemExit(asyncio.run(main(a.carpeta, "/mapa.html" if a.v1 else "/v2/mapa.html", a.solo.split(","),
                                      [int(w) for w in a.anchos.split(",")], a.vistas.split(","))))

"""Recorre la web en Chromium headless: errores JS, consola, peticiones fallidas y capturas.

Requisitos (solo desarrollo): pip install -e ".[ui]" && python -m playwright install chromium
Uso: con el servidor en marcha (python tasks.py dev), python tools/ui_check.py [panel ficha riesgos … movil]
Capturas en data/ui_shots/. Otro servidor: DT_BASE_URL=http://127.0.0.1:8001
Recorre la V1 (vista clásica): la raíz salta a la V2 si no se eligió la clásica (js/ui-choice.js).
"""
import asyncio
import os
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parents[1] / "data" / "ui_shots"
OUT.mkdir(parents=True, exist_ok=True)
BASE = os.environ.get("DT_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
PAGES = [("panel", "/#panel", 9000), ("lugar", "/#lugar", 5000), ("riesgos", "/#riesgos", 6000),
         ("riesgos-mundo", "/#riesgos/mundo", 6000), ("clima", "/#clima", 9000), ("ajustes", "/#ajustes", 3000),
         ("ajustes-apariencia", "/#ajustes/apariencia", 2000), ("fuentes", "/#ajustes/fuentes", 4000),
         ("alias-eventos", "/#eventos", 5000), ("mapa3d", "/mapa.html", 25000)]
# Pasada en móvil (390 × 844): además de los errores, nada debe desbordar a lo ancho
MOBILE = [("movil-panel", "/#panel", 7000), ("movil-riesgos", "/#riesgos", 5000), ("movil-lugar", "/#lugar", 4000),
          ("movil-ajustes", "/#ajustes", 3000)]
only = sys.argv[1:] or [p[0] for p in PAGES] + ["movil"]
CLASICA = "try { localStorage.setItem('otea.ui', 'clasica'); } catch {}"


def watch(page, problems: list[str]) -> None:
    page.on("pageerror", lambda e: problems.append(f"JS: {e}"))
    page.on("console", lambda m: m.type in ("error", "warning") and problems.append(f"console.{m.type}: {m.text[:300]}"))
    page.on("requestfailed", lambda r: problems.append(f"FAILED {r.url[:140]} {r.failure}"))
    page.on("response", lambda r: r.status >= 400 and problems.append(f"HTTP {r.status} {r.url[:140]}"))


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                                               "--ignore-gpu-blocklist"])
        ctx = await browser.new_context(viewport={"width": 1500, "height": 950}, color_scheme="dark")
        await ctx.add_init_script(CLASICA)
        for name, path, wait in PAGES:
            if name not in only:
                continue
            page = await ctx.new_page()
            problems: list[str] = []
            watch(page, problems)
            await page.goto(BASE + path)
            await page.wait_for_timeout(wait)
            if name == "mapa3d":
                await page.screenshot(path=str(OUT / f"{name}.png"))
                await page.click("#viewSeg button[data-v='2d']")
                await page.wait_for_timeout(12000)
                await page.screenshot(path=str(OUT / "mapa2d.png"))
            else:
                await page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
            print(f"== {name}: {len(problems)} problemas")
            for pr in problems[:25]:
                print("   ", pr)
            await page.close()
        if "movil" in only:
            mobile = await browser.new_context(viewport={"width": 390, "height": 844}, color_scheme="light",
                                               is_mobile=True, has_touch=True)
            await mobile.add_init_script(CLASICA)
            for name, path, wait in MOBILE:
                page = await mobile.new_page()
                problems = []
                watch(page, problems)
                await page.goto(BASE + path)
                await page.wait_for_timeout(wait)
                overflow = await page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                if overflow > 1:
                    problems.append(f"desborda {overflow} px a lo ancho")
                await page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
                print(f"== {name}: {len(problems)} problemas")
                for pr in problems[:25]:
                    print("   ", pr)
                await page.close()
        await browser.close()

asyncio.run(main())

"""Recorre el sitio estático de la edición Pages en Chromium headless (como tools/ui_check.py con el servidor).

Uso: python tools/pages_ui_check.py http://127.0.0.1:8012/otea/ [--live]
Sirve el sitio con la misma base que en GitHub Pages (p. ej. una carpeta otea/ dentro de la raíz del servidor).
Comprueba la portada, la V2, la vista clásica (V1) y las páginas de ciudad: errores de JavaScript, peticiones
fallidas, respuestas >= 400 y peticiones a /v1 que no se exportaron (NOT_EXPORTED). Con --live prueba también
«Mi ubicación» (geolocalización simulada; pide la previsión en vivo a Open-Meteo). Capturas en data/ui_shots/pages/.
"""
import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parents[1] / "data" / "ui_shots" / "pages"
PAGES = [("portada", "", 4000), ("portada-comunidad", "#comunitat-valenciana", 3000),
         ("v2", "v2/", 9000), ("v2-lugar", "v2/#lugar", 5000), ("v2-riesgos", "v2/#riesgos", 6000),
         ("v2-clima", "v2/#clima", 8000), ("v2-tema", "v2/#tema", 5000), ("v2-ajustes", "v2/#ajustes", 4000),
         ("v2-mapa", "v2/mapa.html", 20000), ("v2-emergencia", "v2/emergencia.html", 5000),
         ("clasica", "clasica/#panel", 9000), ("clasica-riesgos", "clasica/#riesgos", 6000),
         ("clasica-clima", "clasica/#clima", 8000), ("clasica-mapa", "clasica/mapa.html", 20000),
         ("ciudad-madrid", "c/madrid/madrid/", 8000)]
IGNORED = ("favicon", "Failed to load resource: the server responded with a status of 204")


def watch(page, problems: list[str]) -> None:
    page.on("pageerror", lambda e: problems.append(f"JS: {e}"))
    page.on("console", lambda m: m.type == "error" and not any(i in m.text for i in IGNORED)
            and problems.append(f"console.error: {m.text[:240]}"))
    page.on("requestfailed", lambda r: "ERR_ABORTED" not in (r.failure or "")
            and problems.append(f"FAILED {r.url[:140]} {r.failure}"))

    async def on_response(r):
        if r.status >= 400:
            detail = ""
            if "/v1/" in r.url:
                try:
                    detail = " " + ((await r.json()).get("error") or {}).get("code", "")
                except Exception:  # noqa: BLE001 - cuerpo no JSON
                    pass
            problems.append(f"HTTP {r.status}{detail} {r.url[:160]}")
    page.on("response", lambda r: asyncio.ensure_future(on_response(r)))


async def main(base: str, live: bool) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    total = 0
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                                               "--ignore-gpu-blocklist"])
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
        warm = await ctx.new_page()                     # primera visita: registra el service worker
        await warm.goto(base)
        await warm.wait_for_timeout(4000)
        await warm.close()
        runs = [(ctx, PAGES)]
        mobile = await browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        runs.append((mobile, [("movil-portada", "", 4000), ("movil-v2", "v2/", 8000)]))
        for context, pages in runs:
            for name, path, wait in pages:
                page = await context.new_page()
                problems: list[str] = []
                watch(page, problems)
                await page.goto(base + path)
                await page.wait_for_timeout(wait)
                if context is mobile:
                    wide = await page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
                    if wide:
                        problems.append("desborda a lo ancho en móvil")
                await page.screenshot(path=str(OUT / f"{name}.png"), full_page=not name.endswith("mapa"))
                print(f"== {name}: {len(problems)} problemas")
                for pr in problems[:20]:
                    print("   ", pr)
                total += len(problems)
                await page.close()
        if live:
            geo = await browser.new_context(viewport={"width": 1440, "height": 900}, permissions=["geolocation"],
                                            geolocation={"latitude": 41.3870, "longitude": 2.1700})
            warm = await geo.new_page()
            await warm.goto(base)
            await warm.wait_for_timeout(3000)
            problems = []
            watch(warm, problems)
            await warm.click("#here")
            await warm.wait_for_url("**/v2/**", timeout=15000)
            await warm.wait_for_timeout(9000)
            await warm.screenshot(path=str(OUT / "mi-ubicacion.png"), full_page=True)
            text = await warm.inner_text("body")
            if "Mi ubicación" not in text:
                problems.append("la V2 no muestra «Mi ubicación»")
            print(f"== mi-ubicacion: {len(problems)} problemas")
            for pr in problems[:20]:
                print("   ", pr)
            total += len(problems)
        await browser.close()
    print(f"Total: {total} problemas")
    return 1 if total else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(asyncio.run(main((args[0] if args else "http://127.0.0.1:8012/otea/").rstrip("/") + "/",
                              "--live" in sys.argv)))

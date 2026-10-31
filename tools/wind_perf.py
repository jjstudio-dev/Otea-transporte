"""Mide el viento animado (fase 2 P3): partículas y fotogramas por segundo en 2D y 3D, y el movimiento reducido.

Requisitos: los de tools/ui_check.py. Con el servidor en marcha y el addon `modelos` con una pasada:
    python tools/wind_perf.py [--gpu] [--segundos 10] [--ancho 1440] [--capturas <carpeta>]
Escenario fijo: V2, Península a zoom 5,4, ICON-EU, variable viento y «Viento animado», sin otras capas encendidas.
Sin --gpu usa SwiftShader (CPU, como ui_check): sirve para ver que funciona, no para medir. Con --gpu, la tarjeta del
equipo (ANGLE/D3D11 en Windows). Apunta el navegador, la GPU, el tamaño y los fps medidos. Otro servidor:
DT_BASE_URL=http://127.0.0.1:8001
"""
import argparse
import asyncio
import json
import os
from pathlib import Path

from playwright.async_api import async_playwright

BASE = os.environ.get("DT_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
VIEW = "#40.0000,-3.7000,5.40;v={v};l=base.esri;o=modelos.prediccion"
PREFS = """try {
  localStorage.setItem('otea.modelos', JSON.stringify({ model: 'icon-eu', variable: 'wind_speed_10m', diff: false, flow: true }));
  localStorage.setItem('dt.map.ov', JSON.stringify({ "modelos.prediccion": true }));
} catch {}"""
GPU = """() => { const gl = document.createElement('canvas').getContext('webgl2');
  const x = gl && gl.getExtension('WEBGL_debug_renderer_info');
  return gl ? (x ? gl.getParameter(x.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)) : 'sin WebGL2'; }"""


async def stats(page):
    return await page.evaluate("window.oteaMap?.windStats?.()")


async def wait_on(page, seconds: float = 40):
    for _ in range(int(seconds * 2)):
        s = await stats(page)
        if s and s["on"]:
            return s
        await page.wait_for_timeout(500)
    return await stats(page)


async def main(gpu: bool, seconds: int, width: int, shots: Path | None) -> int:
    args = (["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"] if gpu else
            ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    fails, report = [], {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=args)
        for reduced in ("no-preference", "reduce"):
            ctx = await browser.new_context(viewport={"width": width, "height": 900}, reduced_motion=reduced)
            await ctx.add_init_script(PREFS)
            for view in ("2d", "3d"):
                page = await ctx.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                await page.goto(BASE + "/v2/mapa.html" + VIEW.format(v=view))
                s = await wait_on(page)
                if not s or not s["on"]:
                    fails.append(f"{view}/{reduced}: el viento animado no arrancó ({s})")
                    await page.close()
                    continue
                await page.wait_for_timeout(seconds * 1000)
                s = await stats(page)
                key = f"{view}{' (movimiento reducido)' if reduced == 'reduce' else ''}"
                report[key] = s
                if shots:
                    await page.screenshot(path=str(shots / f"viento-{view}{'-reducido' if reduced == 'reduce' else ''}.png"))
                if reduced == "reduce":
                    # Quietas: con la cámara parada, dos capturas seguidas del mapa salen iguales (el motor puede seguir
                    # dibujando fotogramas por otras razones, así que los fps no sirven para esto)
                    clip = {"x": width // 2 - 200, "y": 250, "width": 400, "height": 400}
                    a = await page.screenshot(clip=clip)
                    await page.wait_for_timeout(1500)
                    b = await page.screenshot(clip=clip)
                    s["quietas"] = a == b
                    if a != b:
                        fails.append(f"{key}: las partículas se mueven")
                elif s["particles"] < 50000:
                    fails.append(f"{key}: solo {s['particles']} partículas")
                if errors:
                    fails.append(f"{key}: errores de JavaScript {errors[:2]}")
                extra = f"  quietas: {'sí' if s['quietas'] else 'no'}" if "quietas" in s else ""
                print(f"{key:28} {s['particles']:6} partículas  {s['fps']:5.1f} fps{extra}")
                await page.close()
            await ctx.close()
        renderer = await (await browser.new_page()).evaluate(GPU)
        report["escenario"] = {"navegador": f"Chromium {browser.version} headless", "gpu": renderer, "ancho": width,
                               "vista": "Península z5,4, ICON-EU viento a 10 m, base Esri", "segundos": seconds}
        await browser.close()
    print(json.dumps(report["escenario"], ensure_ascii=False))
    if shots:
        (shots / "viento.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for f in fails:
        print("FALLA", f)
    return 1 if fails else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gpu", action="store_true", help="la tarjeta gráfica del equipo en lugar de SwiftShader")
    ap.add_argument("--segundos", type=int, default=10)
    ap.add_argument("--ancho", type=int, default=1440)
    ap.add_argument("--capturas", type=Path)
    a = ap.parse_args()
    if a.capturas:
        a.capturas.mkdir(parents=True, exist_ok=True)
    raise SystemExit(asyncio.run(main(a.gpu, a.segundos, a.ancho, a.capturas)))

"""Comprobaciones de interacción del mapa: perfiles, selección, cambios 2D/3D, navegación y móvil.

Requisitos: los de tools/ui_check.py. Con el servidor en marcha y al menos una ubicación:
    python tools/map_check.py [--v1] [--gpu] [--cambios 10] [--capturas <carpeta>]
Lee `window.oteaMap.counts()` (diagnóstico del mapa): capas, fuentes y entidades de cada motor, la cámara y la
selección. Falla (código 1) si algo no se cumple. Otro servidor: DT_BASE_URL=http://127.0.0.1:8001
"""
import argparse
import asyncio
import os
from pathlib import Path

from playwright.async_api import async_playwright

BASE = os.environ.get("DT_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SWIFTSHADER = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
GPU = ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"]
START = "#40.0000,-3.7000,6.00;v=3d"
# Preferencias limpias al abrir el contexto, pero no en cada recarga (se comprueba que se recuerdan)
CLEAN_START = "try { if (!sessionStorage.getItem('mc')) { localStorage.clear(); sessionStorage.setItem('mc', '1'); } } catch {}"
# La predicción en malla con su viento, para animar pasado y futuro juntos
PREDICTION = """try { localStorage.setItem('otea.modelos', JSON.stringify({ model: 'icon-eu', variable: 'temperature_2m', flow: true })); } catch {}"""
# Un Cesium cuyo globo no se puede crear, como en un navegador sin WebGL (el 2D sí funciona)
NO_CESIUM = """(() => { let c; const fail = function () { throw new Error("WebGL no disponible (simulado)"); };
  Object.defineProperty(window, "Cesium", { configurable: true, get: () => c,
    set: (v) => { c = new Proxy(v, { get: (t, k) => (k === "Viewer" ? fail : t[k]) }); } }); })();"""


class Check:
    def __init__(self) -> None:
        self.fails: list[str] = []

    def __call__(self, ok: bool, what: str) -> None:
        print(("OK   " if ok else "FALLA"), what)
        if not ok:
            self.fails.append(what)


async def press(page, selector: str) -> None:
    """Pulsa un botón desde la página (con SwiftShader, las esperas de Playwright a que «se estabilice» se agotan)."""
    await page.evaluate("(s) => document.querySelector(s).click()", selector)


async def counts(page):
    return await page.evaluate("window.oteaMap.counts()")


async def wait_ready(page, view: str, seconds: float = 60) -> None:
    key = "cesium" if view == "3d" else "maplibre"
    for _ in range(int(seconds * 2)):
        c = await page.evaluate("window.oteaMap?.counts?.()")
        if c and c.get(key):
            return
        await page.wait_for_timeout(500)
    raise TimeoutError(f"el motor {view} no arrancó: {c}")


async def main(page_path: str, switches: int, shots: Path | None, gpu: bool) -> int:
    check = Check()
    errors: list[str] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=GPU if gpu else SWIFTSHADER)
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        await ctx.add_init_script(CLEAN_START)
        page = await ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(BASE + page_path + START)
        await wait_ready(page, "3d")
        await page.wait_for_timeout(6000)

        # Perfiles del mapa base
        for prof in ("claro", "terreno", "satelite"):
            await press(page, f"#profileSeg button[data-p='{prof}']")
            await page.wait_for_timeout(400)
            c = await counts(page)
            check(c["profile"] == prof, f"perfil «{prof}» aplicado ({c['profile']})")

        # Selección: un clic en el mapa abre la ficha y deja el anillo
        await page.mouse.click(860, 520)
        await page.wait_for_timeout(1500)
        c = await counts(page)
        check(c["sel"] is not None, "clic en el mapa: hay selección")
        check(not await page.evaluate("document.getElementById('info').classList.contains('empty')"), "la ficha se abre")
        sel = c["sel"]

        # Cambios 2D/3D: sin capas, fuentes ni entidades de más, con la misma vista y la misma selección
        base: dict[str, dict] = {}
        cam0 = c["camera"]
        for i in range(switches):
            view = "2d" if i % 2 == 0 else "3d"
            await press(page, f"#viewSeg button[data-v='{view}']")
            await wait_ready(page, view)
            await page.wait_for_timeout(2500)
            c = await counts(page)
            key = "maplibre" if view == "2d" else "cesium"
            base.setdefault(view, c[key])
            if c[key] != base[view]:
                check(False, f"cambio {i + 1} a {view}: {c[key]} frente a {base[view]}")
        check(True, f"{switches} cambios 2D/3D hechos")
        check(all(c[k] == base[v] for v, k in (("2d", "maplibre"), ("3d", "cesium")) if v in base),
              f"sin capas ni entidades duplicadas: 3D {base.get('3d')} · 2D {base.get('2d')}")
        c = await counts(page)
        cam = c["camera"]
        drift = max(abs(cam["lon"] - cam0["lon"]), abs(cam["lat"] - cam0["lat"]))
        check(drift < 0.2, f"la vista se conserva (desvío {drift:.3f}°)")
        check(abs(cam["height"] / cam0["height"] - 1) < 0.25, f"la distancia se conserva ({cam['height']:.0f} m frente a {cam0['height']:.0f} m)")
        check(c["sel"] is not None and abs(c["sel"]["lon"] - sel["lon"]) < 1e-6, "la selección se conserva")
        # Lo que se ve: la misma franja de latitud en los dos motores (±20 %)
        spans = {}
        for view in ("2d", "3d"):
            await press(page, f"#viewSeg button[data-v='{view}']")
            await wait_ready(page, view)
            await page.wait_for_timeout(2500)
            spans[view] = (await counts(page))["span"]
        ratio = spans["3d"] / spans["2d"] if spans["2d"] and spans["3d"] else 0
        check(0.8 < ratio < 1.25, f"2D y 3D enseñan lo mismo: {spans['2d']:.2f}° frente a {spans['3d']:.2f}° de latitud")

        # Vista girada e inclinada: el rumbo y la inclinación pasan de un motor a otro
        await page.goto("about:blank")
        await page.goto(BASE + page_path + "#40.0000,-3.7000,7.00,30.0,45.0;v=2d")
        await wait_ready(page, "2d")
        await page.wait_for_timeout(3000)
        tilt0 = (await counts(page))["camera"]
        for view in ("3d", "2d"):
            await press(page, f"#viewSeg button[data-v='{view}']")
            await wait_ready(page, view)
            await page.wait_for_timeout(3000)
            t = (await counts(page))["camera"]
            check(abs(t["bearing"] - tilt0["bearing"]) < 2 and abs(t["pitch"] - tilt0["pitch"]) < 3
                  and abs(t["lat"] - tilt0["lat"]) < 0.2, f"vista inclinada en {view}: rumbo {t['bearing']:.1f}°, "
                  f"inclinación {t['pitch']:.1f}° (de {tilt0['bearing']:.1f}° y {tilt0['pitch']:.1f}°), centro {t['lat']:.2f}, {t['lon']:.2f}")

        # Navegación: Mundo, Mi zona y Norte (con movimiento reducido, sin animación)
        await press(page, "#goWorld")
        await page.wait_for_timeout(800)
        world = (await counts(page))["camera"]
        check(world["height"] > 1e7, f"«Mundo» aleja la vista ({world['height']:.0f} m)")
        await press(page, "#goHome")
        await page.wait_for_timeout(800)
        home = (await counts(page))["camera"]
        check(home["height"] < 3e6, f"«Mi zona» acerca a la primera ubicación ({home['lat']:.2f}, {home['lon']:.2f})")
        await press(page, "#goNorth")
        await page.wait_for_timeout(800)
        check(abs((await counts(page))["camera"]["bearing"]) < 1, "«Norte» deja el rumbo a 0")

        # Esc quita la selección y cierra la ficha
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(300)
        check((await counts(page))["sel"] is None, "Esc quita la selección")
        if shots:
            await page.screenshot(path=str(shots / "check-escritorio.png"))
        await page.close()

        # Calidad (M2): Ahorro baja la resolución y quita el MSAA; Alta afina las teselas; se recuerda al recargar
        page = await ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(BASE + page_path + START)
        await wait_ready(page, "3d")
        await page.wait_for_timeout(3000)
        await page.evaluate("document.getElementById('qualityGroup').open = true")
        await press(page, "#qualitySeg button[data-q='battery']")
        await page.wait_for_timeout(500)
        q = (await counts(page))["quality"]
        check(q["key"] == "battery" and q["res3d"] == 1 and q["msaa"] == 1 and q["sse"] == 3, f"«Ahorro» en 3D: {q}")
        await press(page, "#qualitySeg button[data-q='max']")
        await page.wait_for_timeout(1000)
        path = await page.evaluate("location.pathname + location.hash.slice(0, 12)")
        check(path.startswith(page_path + "#"), f"el enlace sigue en el mapa al moverse ({path}…)")
        await page.reload()
        await wait_ready(page, "3d")
        q = (await counts(page))["quality"]
        check(q["key"] == "max" and q["sse"] == 1.5 and q["msaa"] == 4, f"«Alta» se conserva al recargar: {q}")
        await page.evaluate("document.getElementById('qualityGroup').open = true")
        await press(page, "#qualitySeg button[data-q='balanced']")

        # Detalle de cerca y cobertura (M2): PNOA en Madrid a z16, Esri en París; las capas de España lo avisan
        for view in ("3d", "2d"):
            for place, lat, lon, inside in (("Madrid", 40.4169, -3.7035, True), ("París", 48.8566, 2.3522, False)):
                await page.goto("about:blank")
                await page.goto(f"{BASE}{page_path}#{lat},{lon},16.00;v={view}")
                await wait_ready(page, view)
                await page.wait_for_timeout(4000)
                c = await counts(page)
                d = c["detail"]
                check(d["on"] and d["visible"] == inside, f"detalle PNOA en {place} ({view}): {'se ve' if d['visible'] else 'no'} · «{d['note']}»")
                outside = [x for x in c["coverage"] if "fuera" in x]
                check(bool(outside) != inside, f"cobertura en {place} ({view}): {len(outside)} de {len(c['coverage'])} capas de España avisan")
        # Bajo demanda: de lejos no se pide ninguna tesela del detalle
        for view in ("3d", "2d"):
            asked: list[str] = []

            def on_request(r, asked=asked):
                if "/v1/tiles/base.pnoa/" in r.url:
                    asked.append(r.url)
            page.on("request", on_request)
            await page.goto("about:blank")
            await page.goto(f"{BASE}{page_path}#40.0000,-3.7000,6.00;v={view}")
            await wait_ready(page, view)
            await page.wait_for_timeout(5000)
            check(not asked, f"de lejos ({view}, z6) no se pide el detalle: {len(asked)} teselas PNOA")
            page.remove_listener("request", on_request)
        await page.close()

        # Tiempo (M3): «Animar» recorre pasado y predicción con su fundido, sin perder la selección, con la hora, el modelo,
        # la pasada y el plazo a la vista; al parar no quedan capas de más
        await ctx.add_init_script(PREDICTION)
        page = await ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        for view in ("2d", "3d"):
            await page.goto("about:blank")
            await page.goto(f"{BASE}{page_path}#40.0000,-3.7000,6.00;v={view};l=base.esri,eumetview.geocolour;o=modelos.prediccion")
            await wait_ready(page, view)
            for _ in range(60):
                if ((await counts(page))["time"]["steps"]) > 2:
                    break
                await page.wait_for_timeout(500)
            await page.mouse.click(860, 480)
            await page.wait_for_timeout(1500)
            before = await counts(page)
            key = "maplibre" if view == "2d" else "cesium"
            await press(page, "#playBtn")
            seen = set()
            for _ in range(24):
                await page.wait_for_timeout(500)
                c = await counts(page)
                seen.add(c["time"]["at"])
            await press(page, "#playBtn")
            await page.wait_for_timeout(2500)
            c = await counts(page)
            check(len(seen) >= 4, f"tiempo ({view}): la animación avanza ({len(seen)} horas en 12 s de {c['time']['steps']})")
            check(c["sel"] is not None and before["sel"] is not None, f"tiempo ({view}): la selección se mantiene al animar")
            chip = c["time"]["chip"] or ""
            check("pasada" in chip and "+" in chip, f"tiempo ({view}): rótulo con hora, modelo, pasada y plazo «{chip}»")
            grow = {k: c[key][k] - before[key][k] for k in before[key]}
            limit = 1 if view == "3d" else 2        # en 2D, la gemela «~b» de la capa con hora se queda creada
            check(all(v <= limit for v in grow.values()), f"tiempo ({view}): sin capas sueltas al parar ({grow})")
        await page.close()

        # Sin globo 3D (WebGL que falla): el mapa se abre en 2D con el 3D desactivado y sin errores
        broken = await browser.new_context(viewport={"width": 1440, "height": 900})
        await broken.add_init_script(NO_CESIUM)
        page = await broken.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(BASE + page_path + START)
        await wait_ready(page, "2d")
        c = await counts(page)
        check(c["view"] == "2d" and c["view3dDisabled"], f"sin WebGL para el 3D, abre en 2D ({c['view']}, 3D desactivado: {c['view3dDisabled']})")
        await broken.close()

        # Móvil: el panel empieza plegado y la ficha no ocupa sitio hasta elegir algo
        mob = await browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        await mob.add_init_script(CLEAN_START)
        page = await mob.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(BASE + page_path + "#40.4168,-3.7038,9.00;v=2d")
        await wait_ready(page, "2d")
        await page.wait_for_timeout(4000)
        check(await page.evaluate("document.getElementById('controls').classList.contains('folded')"), "móvil: panel plegado")
        check(not await page.is_visible("#info"), "móvil: sin ficha hasta elegir algo")
        await page.mouse.click(195, 560)
        await page.wait_for_timeout(1500)
        check(await page.is_visible("#info"), "móvil: la ficha aparece abajo al elegir")
        overflow = await page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check(overflow <= 1, f"móvil: sin desborde a lo ancho ({overflow} px)")
        if shots:
            await page.screenshot(path=str(shots / "check-movil.png"))
        await browser.close()
    check(not errors, f"sin errores de JavaScript ({errors[:3]})")
    print(f"{len(check.fails)} fallos")
    return 1 if check.fails else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--v1", action="store_true", help="la vista clásica (/mapa.html) en lugar de la V2")
    ap.add_argument("--cambios", type=int, default=10)
    ap.add_argument("--capturas", type=Path)
    ap.add_argument("--gpu", action="store_true", help="la tarjeta gráfica del equipo en lugar de SwiftShader")
    a = ap.parse_args()
    if a.capturas:
        a.capturas.mkdir(parents=True, exist_ok=True)
    raise SystemExit(asyncio.run(main("/mapa.html" if a.v1 else "/v2/mapa.html", a.cambios, a.capturas, a.gpu)))

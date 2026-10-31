"""Preparar e ingerir en una ejecución suelta (edición Pages: GitHub Actions cada 30 min).

Uso:
  python tools/pages_run.py setup     # ciudades de ciudades.yaml en la base y ajustes de pages.yaml
  python tools/pages_run.py ingest    # lanza las tareas cuyo cron ha tocado desde la última ejecución
  python tools/pages_run.py ingest --all --timeout 1200

Usa los mismos ajustes DT_* que `dash-tiempo serve`, pero con el planificador apagado: la app arranca (plugins,
bus, almacén), se lanzan las tareas que tocan, en paralelo, y se cierra. Cuándo corrió cada tarea se guarda
en <data_dir>/pages_run_state.json, junto a la base (va en la caché de Actions).
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from pages_common import load_cities, load_config  # noqa: E402

STATE_FILE = "pages_run_state.json"
MAX_LOOKBACK = timedelta(days=7)


def due(schedule: str | None, last: datetime | None, now: datetime) -> bool:
    """¿Ha tocado el cron en algún minuto de (last, now]? Sin ejecución previa, siempre."""
    from dash_core.cron import parse_cron
    from dash_core.scheduler import cron_matches
    if last is None:
        return True
    if not schedule:
        return False
    fields = parse_cron(schedule)
    t = max(last, now - MAX_LOOKBACK).replace(second=0, microsecond=0) + timedelta(minutes=1)
    while t <= now:
        if cron_matches(fields, t):
            return True
        t += timedelta(minutes=1)
    return False


def _app():
    from dash_api.main import create_app
    from dash_core.config import Settings
    base = Settings()       # DT_* del entorno; encima, planificador apagado y los plugins sin sentido en Pages
    disabled = list(dict.fromkeys([*base.disabled_plugins, *load_config().get("disabled_plugins", [])]))
    return create_app(base.model_copy(update={"scheduler": "off", "disabled_plugins": disabled}))


async def setup(app) -> dict:
    """Ajustes de pages.yaml y ciudades: añade las que faltan (por site_key), actualiza nombre y zona y borra las
    que no están. No publica location.created: la siguiente ingesta trae todas las ciudades de una vez (con el
    evento, nieve y open-meteo preguntarían una vez por cada ciudad nueva)."""
    from dash_core.plugins import settings as plugin_settings
    from dash_core.store.models import cell_key
    store, registry = app.state.store, app.state.registry
    applied = {}
    for pid, values in (load_config().get("plugin_settings") or {}).items():
        p = registry.plugins.get(pid)
        if p is None or p.manifest is None:
            print(f"aviso: plugin {pid} no está; sus ajustes no se aplican")
            continue
        saved = await store.kv_get(plugin_settings.kv_key(pid)) or {}
        saved.update(plugin_settings.validate(p.manifest.settings, values))
        await store.kv_set(plugin_settings.kv_key(pid), saved)
        applied[pid] = saved
    cities = load_cities()
    community = {c["slug"]: c["name"] for c in cities["communities"]}
    wanted = {cell_key(c["lat"], c["lon"]): c for c in cities["cities"]}
    existing = {loc["site_key"]: loc for loc in await store.list_locations()}
    added = removed = 0
    for site, loc in existing.items():
        if site not in wanted:
            await store.delete_location(loc["id"])
            removed += 1
    for order, (site, c) in enumerate(wanted.items()):
        fields = {"name": c["name"], "country": "España", "admin1": community[c["community"]],
                  "timezone": c["timezone"], "watch_radius_km": 150, "sort_order": order}
        if site in existing:
            await store.update_location(existing[site]["id"], **fields)
        else:
            loc = await store.add_location(name=c["name"], lat=c["lat"], lon=c["lon"], country="España",
                                           admin1=community[c["community"]], timezone=c["timezone"],
                                           watch_radius_km=150)
            await store.update_location(loc["id"], sort_order=order)
            added += 1
    return {"cities": len(wanted), "added": added, "removed": removed, "settings": applied}


async def ingest(app, state: dict, *, run_all: bool, timeout_s: float) -> list[dict]:
    from dash_core.timeutil import utcnow
    now = utcnow()
    skip = set(load_config().get("skip_tasks", []))
    tasks = [t for t in [*app.state.registry.tasks(), *app.state.core_tasks] if t.name not in skip]
    chosen = [t for t in tasks if run_all or due(t.schedule, datetime.fromisoformat(state[t.name])
                                                 if t.name in state else None, now)]

    async def one(task) -> dict:
        t0 = time.monotonic()
        try:
            await asyncio.wait_for(task.fn(), timeout_s)
            result = {"task": task.name, "ok": True}
        except TimeoutError:
            result = {"task": task.name, "ok": False, "error": f"más de {timeout_s:.0f} s"}
        except Exception as exc:  # noqa: BLE001 - una fuente caída no para las demás
            result = {"task": task.name, "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        state[task.name] = now.isoformat()
        return {**result, "seconds": round(time.monotonic() - t0, 1)}

    return list(await asyncio.gather(*(one(t) for t in chosen)))


def _summary(results: list[dict]) -> str:
    lines = ["| Tarea | Resultado | s |", "|---|---|---|"]
    for r in sorted(results, key=lambda r: (r["ok"], r["task"])):
        lines.append(f"| `{r['task']}` | {'✅' if r['ok'] else '❌ ' + r['error']} | {r['seconds']} |")
    ok = sum(r["ok"] for r in results)
    return f"**Ingesta:** {ok}/{len(results)} tareas correctas\n\n" + "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # consola de Windows (cp1252)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["setup", "ingest"])
    ap.add_argument("--all", action="store_true", help="todas las tareas, toque o no")
    ap.add_argument("--timeout", type=float, default=1200, help="segundos como mucho por tarea")
    args = ap.parse_args(argv)
    from fastapi.testclient import TestClient

    app = _app()
    state_path = Path(app.state.settings.data_dir) / STATE_FILE
    with TestClient(app) as client:
        if args.command == "setup":
            print(json.dumps(client.portal.call(setup, app), ensure_ascii=False, indent=1))
            return 0
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        results = client.portal.call(lambda: ingest(app, state, run_all=args.all, timeout_s=args.timeout))
    state_path.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    text = _summary(results)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    # Una fuente caída no rompe el workflow: se publica lo demás. Solo falla si no ha ido bien ninguna
    return 0 if not results or any(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

"""CLI `dash-tiempo`. Uso: dash-tiempo <orden> [opciones]   (o python -m dash_api.cli)

  init                       crea las carpetas (fuera de carpetas sincronizadas) y la configuración
  doctor                     comprueba la instalación: rutas, base de datos, disco, plugins, seguridad y red
  serve                      API + web (por defecto en DT_BIND:DT_PORT, 127.0.0.1:8000)
  user set-password          contraseña del dueño para entrar en la web (argon2id)
  apikey create NOMBRE -s SCOPE [-s …] [--rate N]   crea una API key (el token se muestra una sola vez)
  apikey list | apikey revoke ID
  backup                     copia en caliente de la base SQLite (con rotación)
  restore FICHERO --yes      restaura una copia (con el servidor parado)
  db upgrade                 aplica las migraciones pendientes del esquema
  plugin list | plugin new ID [--declarative]
  version
"""

import argparse
import asyncio
import getpass
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from dash_core import CORE_API_VERSION, __version__, paths, retention
from dash_core.auth import SCOPES, hash_token, is_loopback, new_token, valid_scope
from dash_core.backup import list_backups, make_backup, restore_backup
from dash_core.config import get_settings
from dash_core.disk import disk_state
from dash_core.store import create_store, sqlite_migrations

ENV_TEMPLATE = """# Configuración de Otea (variables DT_*).
# Se lee de aquí y, encima, del .env del directorio actual.
# DT_BIND=127.0.0.1          # 0.0.0.0 o la IP de la VPN para tus apps (obliga a autenticarse)
# DT_PORT=8000
# DT_CONTACT=tu-email@ejemplo.org   # lo piden MET Norway, Nominatim, Wikipedia…
# DT_LOG_FORMAT=json
# DT_BACKUP_KEEP=7
"""


def _with_store(fn):
    """Ejecuta una corrutina fn(store) con el almacén configurado y lo cierra al terminar."""
    store = create_store(get_settings())
    try:
        return asyncio.run(fn(store))
    finally:
        store.close()


# ------------------------------------------------------------------ instalación
def cmd_init(args) -> int:
    settings = get_settings()
    root = paths.app_root()
    for d in (settings.data_dir, settings.secrets_dir, paths.config_dir(), paths.user_plugins_dir()):
        d.mkdir(parents=True, exist_ok=True)
        print(f"carpeta {d}")
    env = paths.config_dir() / ".env"
    if not env.exists():
        env.write_text(ENV_TEMPLATE, encoding="utf-8", newline="\n")
        print(f"creado {env}")
    _with_store(lambda store: store.ping())  # crea la base y aplica las migraciones
    print(f"base de datos lista en {settings.data_dir / 'dash.sqlite3'}")
    print(f"\nCarpeta de Otea: {root}")
    print("Siguiente: dash-tiempo user set-password · dash-tiempo doctor · dash-tiempo serve")
    return 0


OK, WARN, ERR = "OK", "AVISO", "ERROR"


def _checks(args) -> list[tuple[str, str, str]]:
    settings = get_settings()
    out: list[tuple[str, str, str]] = [(OK, "versión", f"otea {__version__} · core_api {CORE_API_VERSION}")]
    # Wikimedia (Wikipedia, Wikidata, Commons) y Nominatim rechazan un User-Agent sin contacto real
    if settings.contact.endswith("@localhost") or "@" not in settings.contact and "://" not in settings.contact:
        out.append((WARN, "contacto para las APIs", f"DT_CONTACT={settings.contact}: pon un correo o una URL tuya; "
                    "sin ello Wikipedia y Wikidata responden 403"))
    else:
        out.append((OK, "contacto para las APIs", settings.contact))

    # rutas
    for name, path in (("datos", settings.data_dir), ("secretos", settings.secrets_dir)):
        synced = paths.synced_folder(path)
        if not path.exists():
            out.append((WARN, f"carpeta de {name}", f"{path} no existe (dash-tiempo init)"))
        else:
            # Informativo: si la carpeta la copia un servicio de sincronización, lo seguro es copiar backups/
            # (instantáneas de un solo fichero) y no la base viva con su -wal.
            note = f" · dentro de {synced}: para copias externas, copia backups/" if synced and name == "datos" else ""
            out.append((OK, f"carpeta de {name}", str(path.resolve()) + note))

    # base de datos
    db = settings.data_dir / "dash.sqlite3"
    if settings.storage_backend == "postgres":
        try:
            from dash_core.store.postgres import PostgresStore
            store = PostgresStore(settings.db_dsn, min_size=1, max_size=1)
            try:
                info = asyncio.run(store.ping())
            finally:
                store.close()
            ext = ", ".join(info["extensions"]) or "sin TimescaleDB ni PostGIS"
            out.append((OK, "base de datos", f"PostgreSQL {info['version']} · esquema v{info['schema_version']}"
                        f" · {ext} · {settings.db_host}:{settings.db_port}/{settings.db_name}"))
        except Exception as exc:  # noqa: BLE001 - doctor informa, no falla
            out.append((ERR, "base de datos", f"PostgreSQL no disponible en {settings.db_host}:{settings.db_port}"
                        f" ({type(exc).__name__}: {str(exc)[:120]})"))
    elif settings.storage_backend != "sqlite":
        out.append((ERR, "base de datos", f"DT_STORAGE_BACKEND={settings.storage_backend!r} no válido"))
    elif not db.exists():
        out.append((WARN, "base de datos", f"{db} aún no existe (se crea al arrancar o con dash-tiempo init)"))
    else:
        try:
            with closing(sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)) as c:
                quick = c.execute("PRAGMA quick_check").fetchone()[0]
                row = c.execute("SELECT value FROM kv WHERE key='schema_version'").fetchone()
            version = int(row[0]) if row else 1
            latest = max(v for v, _ in sqlite_migrations.MIGRATIONS)
            size = db.stat().st_size / 1048576
            if quick != "ok":
                first = " ".join(quick.split())[:140]
                out.append((ERR, "base de datos", f"DAÑADA ({first}…). Restaura una copia: dash-tiempo restore"))
            else:
                out.append((OK if version == latest else WARN, "base de datos",
                            f"íntegra · esquema v{version}/{latest} · {size:.1f} MB"
                            + ("" if version == latest else " (se migrará al arrancar, con copia previa)")))
        except sqlite3.Error as exc:
            out.append((ERR, "base de datos", f"no se puede abrir: {exc}"))

    # disco y copias
    try:
        cfg = retention.load(settings)
        out.append((OK, "retención", cfg.source if cfg.source.endswith(".yaml") else
                    "por defecto (todo indefinido salvo estelas, ejecuciones e instantáneas)"))
    except ValueError as exc:
        cfg = retention.defaults(settings)
        out.append((ERR, "retención", f"retention.yaml inválido: {exc}"))
    disk = disk_state(settings.data_dir, warn_used=cfg.disk_warn_used, act_used=cfg.disk_act_used)
    level = {"ok": OK, "warn": WARN, "act": WARN, "critical": ERR}.get(disk["state"], ERR)
    detail = (f"{disk['free_bytes'] / 1e9:.1f} GB libres · {100 * disk['used_ratio']:.0f} % usado"
              if "free_bytes" in disk else disk.get("error", "desconocido"))
    if disk["state"] == "act":
        detail += " · se aplican las reglas sacrificables"
    out.append((level, "disco", detail))
    backups = list_backups(settings.data_dir, "postgres" if settings.storage_backend == "postgres" else "sqlite")
    out.append((OK if backups else WARN, "copias de seguridad",
                f"{len(backups)} · última {backups[-1].name}" if backups else "ninguna (dash-tiempo backup)"))

    # plugins
    from dash_core.plugins import PluginRegistry
    registry = PluginRegistry(settings).discover()
    for p in sorted(registry.plugins.values(), key=lambda x: x.id):
        level = OK if p.status == "loaded" else WARN if p.status in (
            "needs_key", "disabled", "needs_device", "needs_dependency") else ERR
        summary = p.summary()
        detail = p.status + (f" · falta {', '.join(summary['missing_secrets'])}" if p.status == "needs_key" else "")
        detail += f" · {p.error}" if p.error else ""
        detail += f" · {summary['install_hint']}" if summary["install_hint"] else ""
        out.append((level, f"plugin {p.id}", detail))

    # caducidad de las keys
    from dash_core import keys as keys_mod
    try:
        key_store = create_store(settings)
        try:
            report = asyncio.run(keys_mod.keys_report(registry, registry.secrets, key_store))
        finally:
            key_store.close()
        for k in report:
            if k["status"] == "missing":
                continue        # ya lo dice el estado needs_key del plugin
            level = ERR if k["status"] in ("urgent", "expired") else WARN if k["status"] == "warn" else OK
            when = f"caduca el {k['expires_at'][:10]} ({k['days_left']:.0f} días)" if k["expires_at"] \
                else "sin fecha de caducidad conocida (dash-tiempo keys set-expiry)"
            out.append((level, f"key {k['name']}", when))
    except Exception as exc:  # noqa: BLE001 - sin almacén, el resto del diagnóstico sigue
        out.append((WARN, "keys", f"no se pudo comprobar: {type(exc).__name__}"))

    # seguridad
    try:
        settings.check_security()
        if settings.auth_enabled:
            owner = _with_store(lambda store: store.kv_get("auth.owner"))
            keys = _with_store(lambda store: store.list_api_keys()) if db.exists() else []
            active = [k for k in keys if not k["revoked"]]
            out.append((OK if owner else WARN, "autenticación",
                        f"obligatoria (escucha en {settings.bind}) · dueño "
                        f"{'configurado' if owner else 'SIN contraseña'} · {len(active)} API keys activas"))
        else:
            out.append((OK, "autenticación", f"desactivada: solo local ({settings.bind})"
                        if is_loopback(settings.bind) else "desactivada"))
    except RuntimeError as exc:
        out.append((ERR, "autenticación", str(exc)))

    # red
    if not args.offline and settings.connectivity_probes and not settings.http_replay:
        from dash_core.connectivity import ConnectivityMonitor

        async def probe():
            m = ConnectivityMonitor(settings.connectivity_probes, user_agent=settings.user_agent)
            try:
                return await m.check(), m.details
            finally:
                await m.stop()
        state, details = asyncio.run(probe())
        out.append((OK if state == "online" else WARN, "conexión", f"{state} · " + ", ".join(
            f"{u.split('/')[2]} {'ok' if d['ok'] else d.get('error', d.get('status'))}" for u, d in details.items())))
    return out


def cmd_doctor(args) -> int:
    results = _checks(args)
    width = max(len(name) for _, name, _ in results)
    for level, name, detail in results:
        print(f"[{level:<5}] {name:<{width}}  {detail}")
    errors = [r for r in results if r[0] == ERR]
    print(f"\n{len(errors)} errores, {sum(1 for r in results if r[0] == WARN)} avisos")
    return 1 if errors else 0


# ------------------------------------------------------------------ servidor
def cmd_serve(args) -> int:
    import uvicorn

    from dash_core import logsetup

    settings = get_settings()
    if args.host:
        settings.bind = args.host
    settings.check_security()
    host, port = settings.bind, args.port or settings.port
    target = "dash_api.main:app_factory" if args.api_only else "dash_api.devserver:dev_factory"
    logsetup.configure(settings.log_format, settings.log_file, settings.log_level)
    print(f"Otea {__version__} en http://{host}:{port}  (autenticación: "
          f"{'obligatoria' if settings.auth_enabled else 'desactivada, solo local'})")
    uvicorn.run(target, factory=True, host=host, port=port, proxy_headers=args.api_only,
                forwarded_allow_ips="*" if args.api_only else None, log_config=None)
    return 0


async def _esperar_parada() -> None:
    import asyncio

    await asyncio.Event().wait()


def cmd_collect(args) -> int:
    """Recolector sin web ni puerto: plugins y planificador con el mismo ciclo de vida que la API."""
    import asyncio

    from dash_core import logsetup

    from .main import create_app

    settings = get_settings()
    settings.scheduler = "inprocess"
    logsetup.configure(settings.log_format, settings.log_file, settings.log_level)
    app = create_app(settings)

    async def run() -> None:
        async with app.router.lifespan_context(app):
            print(f"Otea {__version__}: recolectando sin web (Ctrl+C para parar)")
            await _esperar_parada()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    return 0


# ------------------------------------------------------------------ dueño y keys
def cmd_set_password(args) -> int:
    from .security import set_owner_password

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Nueva contraseña del dueño: ")
        if getpass.getpass("Repítela: ") != password:
            print("No coinciden", file=sys.stderr)
            return 1
    try:
        _with_store(lambda store: set_owner_password(store, password))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print("Contraseña guardada. Las sesiones abiertas se han cerrado.")
    return 0


def cmd_apikey_create(args) -> int:
    bad = [s for s in args.scope if not valid_scope(s)]
    if bad:
        print(f"Scopes desconocidos: {bad}. Válidos: {sorted(SCOPES)} e ingest:<schema>", file=sys.stderr)
        return 1
    token = new_token()
    key = _with_store(lambda store: store.add_api_key(name=args.name, token_hash=hash_token(token),
                                                      scopes=args.scope, rate_per_min=args.rate))
    print(f"Key {key['id']} ({key['name']}) scopes={','.join(key['scopes'])}")
    print(f"Token (guárdalo ahora, no se volverá a mostrar):\n{token}")
    return 0


def cmd_apikey_list(args) -> int:
    keys = _with_store(lambda store: store.list_api_keys())
    if not keys:
        print("No hay API keys")
    for k in keys:
        state = "REVOCADA" if k["revoked"] else "activa"
        print(f"{k['id']}  {k['name']:<20} {state:<9} {','.join(k['scopes']):<40} "
              f"creada {k['created_at']}  último uso {k['last_used_at'] or '-'}")
    return 0


def cmd_apikey_revoke(args) -> int:
    if _with_store(lambda store: store.revoke_api_key(args.id)):
        print(f"Key {args.id} revocada")
        return 0
    print(f"Key desconocida o ya revocada: {args.id}", file=sys.stderr)
    return 1


# ------------------------------------------------------------------ datos
def cmd_backup(args) -> int:
    settings = get_settings()
    info = _with_store(lambda store: make_backup(store, settings.data_dir, keep=args.keep or settings.backup_keep))
    print(f"copia {info['path']} ({info['bytes'] / 1048576:.1f} MB, esquema v{info['schema_version']})")
    for name in info["removed"]:
        print(f"rotación: borrada {name}")
    return 0


def cmd_restore(args) -> int:
    settings = get_settings()
    if settings.storage_backend == "postgres":
        print("En PostgreSQL restaura con: pg_restore --clean --if-exists --no-owner -d <dsn> <copia>.pgdump "
              "(con el servidor parado)", file=sys.stderr)
        return 2
    if not args.yes:
        print("Restaurar sustituye la base actual (se aparta como .pre-restore-<fecha>). Para el servidor antes "
              "y repite con --yes.", file=sys.stderr)
        return 2
    try:
        info = restore_backup(Path(args.file), settings.data_dir)
    except (FileNotFoundError, RuntimeError, sqlite3.Error) as exc:
        print(f"No se puede restaurar: {exc}", file=sys.stderr)
        return 1
    print(f"restaurada {info['restored']} desde {info['from']}")
    for name in info["previous"]:
        print(f"anterior apartada: {name}")
    return 0


def cmd_db_upgrade(args) -> int:
    def show(store):
        async def _v():
            return getattr(store, "schema_version", None)
        return _v()
    version = _with_store(show)
    print(f"esquema al día (v{version})")
    return 0


def _open_store(spec: str, settings):
    """sqlite | sqlite:RUTA | postgres | postgres:DSN  →  almacén abierto (y migrado)."""
    from dash_core.store import SQLiteStore
    kind, _, rest = spec.partition(":")
    if kind == "sqlite":
        return SQLiteStore(Path(rest) if rest else settings.data_dir / "dash.sqlite3")
    if kind == "postgres":
        from dash_core.store.postgres import PostgresStore
        return PostgresStore(rest or settings.db_dsn, max_size=2)
    raise ValueError(f"almacén {spec!r}: usa sqlite, sqlite:RUTA, postgres o postgres:DSN")


def _store_label(spec: str, settings) -> str:
    kind, _, rest = spec.partition(":")
    if kind == "sqlite":
        return f"sqlite:{Path(rest).resolve() if rest else settings.data_dir / 'dash.sqlite3'}"
    return f"postgres:{settings.db_host}:{settings.db_port}/{settings.db_name}" if not rest else "postgres:<dsn>"


def cmd_db_copy(args) -> int:
    """Copia el historial entre almacenes. Con el servidor parado, para que no cambie a medias."""
    from dash_core.store.copy import copy_store

    settings = get_settings()
    if _store_label(args.source, settings) == _store_label(args.target, settings):
        print("El origen y el destino son el mismo almacén", file=sys.stderr)
        return 2
    tables = [t.strip() for t in args.tables.split(",")] if args.tables else None
    try:
        source = _open_store(args.source, settings)
    except Exception as exc:  # noqa: BLE001
        print(f"No se puede abrir el origen ({args.source}): {exc}", file=sys.stderr)
        return 1
    try:
        target = _open_store(args.target, settings)
    except Exception as exc:  # noqa: BLE001
        source.close()
        print(f"No se puede abrir el destino ({args.target}): {exc}", file=sys.stderr)
        return 1

    async def _copy():
        occupied = {t: n for t in ("locations", "observations", "events")
                    if (n := await target.count_rows(t))}
        if occupied and not (args.yes or args.dry_run):
            print(f"El destino ya tiene datos ({occupied}). La copia los fusiona (upsert, sin borrar nada); "
                  "repite con --yes para seguir.", file=sys.stderr)
            return None

        def progress(table: str, done: int, total: int) -> None:
            print(f"\r  {table:<16} {done:>10,} / {total:,}".replace(",", "."), end="", flush=True)

        print(f"{_store_label(args.source, settings)}  ->  {_store_label(args.target, settings)}"
              + ("  (simulación: no se escribe nada)" if args.dry_run else ""))
        return await copy_store(source, target, tables=tables, batch=args.batch, dry_run=args.dry_run,
                                progress=None if args.dry_run else progress)

    try:
        report = asyncio.run(_copy())
    except ValueError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 2
    finally:
        source.close()
        target.close()
    if report is None:
        return 1
    print("\r" + " " * 50 + "\r", end="")
    print(f"{'tabla':<16} {'origen':>10} {'copiadas':>10} {'destino':>10}")
    for name, t in report.tables.items():
        flag = "" if args.dry_run or t["target"] >= t["source"] else "  FALTAN FILAS"
        print(f"{name:<16} {t['source']:>10} {t['copied']:>10} {t['target']:>10}{flag}")
    if args.dry_run:
        return 0
    if not report.ok:
        print(f"La copia está incompleta en: {', '.join(report.mismatches)}", file=sys.stderr)
        return 1
    print("copia completa y verificada")
    return 0


# ------------------------------------------------------------------ caducidad de las API keys
KEY_STATUS = {"missing": "FALTA", "unknown": "sin fecha", "ok": "OK", "warn": "AVISO", "urgent": "URGENTE",
              "expired": "CADUCADA"}


def _keys_context():
    from dash_core.plugins import PluginRegistry
    settings = get_settings()
    return PluginRegistry(settings).discover(), create_store(settings)


def cmd_keys(args) -> int:
    from dash_core import keys as keys_mod
    registry, store = _keys_context()
    try:
        report = asyncio.run(keys_mod.keys_report(registry, registry.secrets, store))
    finally:
        store.close()
    if not report:
        print("Ningún plugin pide keys.")
        return 0
    for k in report:
        when = f"caduca {k['expires_at'][:10]} ({k['days_left']:.0f} días, {k['expiry_source']})" \
            if k["expires_at"] else ""
        print(f"{KEY_STATUS[k['status']]:<9} {k['name']:<24} {when}")
        if k["status"] in ("missing", "warn", "urgent", "expired") and k["renew_url"]:
            print(f"{'':<9} renovar: {k['renew_url']} -> secrets/{k['name']}")
    return 1 if any(k["status"] in ("urgent", "expired") for k in report) else 0


def cmd_keys_set_expiry(args) -> int:
    from datetime import UTC, datetime

    from dash_core import keys as keys_mod
    from dash_core.timeutil import iso
    registry, store = _keys_context()
    try:
        if args.name not in keys_mod.required_keys(registry):
            print(f"Ningún plugin pide la key {args.name}", file=sys.stderr)
            return 2
        expires = None
        if args.date.lower() not in ("none", "auto"):
            expires = iso(datetime.fromisoformat(args.date[:10]).replace(tzinfo=UTC, hour=23, minute=59))
        asyncio.run(keys_mod.set_manual_expiry(store, registry.secrets, args.name, expires))
        asyncio.run(keys_mod.KeysWatch(registry, store)())
    except LookupError:
        print(f"Aún no has guardado la key {args.name} en {get_settings().secrets_dir}", file=sys.stderr)
        return 1
    except ValueError:
        print("La fecha debe ser AAAA-MM-DD (o 'auto' para volver a la automática)", file=sys.stderr)
        return 2
    finally:
        store.close()
    print(f"{args.name}: caducidad {'automática' if expires is None else expires[:10]}")
    return 0


# ------------------------------------------------------------------ plugins
def cmd_plugin_list(args) -> int:
    from dash_core.plugins import PluginRegistry

    registry = PluginRegistry(get_settings()).discover()
    for p in sorted(registry.plugins.values(), key=lambda x: x.id):
        m = p.manifest
        print(f"{p.id:<14} {p.status:<10} {(m.version if m else '-'):<8} {(m.category if m else '-'):<9} "
              f"{p.origin}" + (f"  · {p.error}" if p.error else ""))
    return 0


def cmd_plugin_new(args) -> int:
    root = Path(__file__).resolve().parents[3]
    tool = root / "tools" / "new_plugin.py"
    if not tool.exists():
        print("La plantilla new-plugin solo está disponible en una copia del repositorio", file=sys.stderr)
        return 1
    import runpy
    sys.argv = ["new-plugin", args.id, *(["--declarative"] if args.declarative else []),
                "--plugins-dir", str(args.plugins_dir or paths.user_plugins_dir())]
    runpy.run_path(str(tool), run_name="__main__")
    return 0


def cmd_version(args) -> int:
    print(f"otea {__version__} (core_api {CORE_API_VERSION})")
    return 0


# ------------------------------------------------------------------ parser
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="otea", description="Otea — Tu observatorio del entorno (antes Dash Tiempo; alias: dash-tiempo)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="crea carpetas, configuración y base de datos").set_defaults(fn=cmd_init)
    d = sub.add_parser("doctor", help="comprueba la instalación")
    d.add_argument("--offline", action="store_true", help="no comprobar la conexión a Internet")
    d.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("serve", help="arranca la API y la web")
    s.add_argument("--host", help="dirección de escucha (por defecto DT_BIND)")
    s.add_argument("--port", type=int, help="puerto (por defecto DT_PORT)")
    s.add_argument("--api-only", action="store_true", help="solo la API (la web la sirve Caddy)")
    s.set_defaults(fn=cmd_serve)

    sub.add_parser("collect", help="recolecta datos en segundo plano, sin web ni API").set_defaults(fn=cmd_collect)

    u = sub.add_parser("user", help="dueño de la web").add_subparsers(dest="user_cmd", required=True)
    sp = u.add_parser("set-password", help="fija la contraseña del dueño")
    sp.add_argument("--password-stdin", action="store_true", help="lee la contraseña de la entrada estándar")
    sp.set_defaults(fn=cmd_set_password)

    k = sub.add_parser("apikey", help="API keys para tus apps").add_subparsers(dest="key_cmd", required=True)
    kc = k.add_parser("create", help="crea una key")
    kc.add_argument("name")
    kc.add_argument("-s", "--scope", action="append", required=True, help="repetible: read:weather, stream, …")
    kc.add_argument("--rate", type=int, help="peticiones por minuto (por defecto DT_RATE_LIMIT_PER_MIN)")
    kc.set_defaults(fn=cmd_apikey_create)
    k.add_parser("list", help="lista las keys").set_defaults(fn=cmd_apikey_list)
    kr = k.add_parser("revoke", help="revoca una key")
    kr.add_argument("id")
    kr.set_defaults(fn=cmd_apikey_revoke)

    b = sub.add_parser("backup", help="copia de seguridad en caliente")
    b.add_argument("--keep", type=int, help="copias a conservar (por defecto DT_BACKUP_KEEP)")
    b.set_defaults(fn=cmd_backup)
    r = sub.add_parser("restore", help="restaura una copia (servidor parado)")
    r.add_argument("file")
    r.add_argument("--yes", action="store_true")
    r.set_defaults(fn=cmd_restore)
    db = sub.add_parser("db", help="esquema de la base").add_subparsers(dest="db_cmd", required=True)
    db.add_parser("upgrade", help="aplica las migraciones pendientes").set_defaults(fn=cmd_db_upgrade)
    dc = db.add_parser("copy", help="copia el historial a otro almacén (p. ej. de SQLite a PostgreSQL)")
    dc.add_argument("--from", dest="source", required=True, help="sqlite, sqlite:RUTA, postgres o postgres:DSN")
    dc.add_argument("--to", dest="target", required=True, help="sqlite, sqlite:RUTA, postgres o postgres:DSN")
    dc.add_argument("--tables", help="solo estas tablas, separadas por comas")
    dc.add_argument("--batch", type=int, default=5000, help="filas por lote (por defecto 5000)")
    dc.add_argument("--dry-run", action="store_true", help="solo cuenta lo que se copiaría")
    dc.add_argument("--yes", action="store_true", help="fusiona aunque el destino ya tenga datos")
    dc.set_defaults(fn=cmd_db_copy)

    ky = sub.add_parser("keys", help="caducidad de las API keys de los plugins")
    ky.set_defaults(fn=cmd_keys)
    kys = ky.add_subparsers(dest="keys_cmd")
    ke = kys.add_parser("set-expiry", help="fija a mano la caducidad de una key (AAAA-MM-DD o 'auto')")
    ke.add_argument("name")
    ke.add_argument("date")
    ke.set_defaults(fn=cmd_keys_set_expiry)

    pl = sub.add_parser("plugin", help="plugins").add_subparsers(dest="plugin_cmd", required=True)
    pl.add_parser("list", help="plugins encontrados y su estado").set_defaults(fn=cmd_plugin_list)
    pn = pl.add_parser("new", help="esqueleto de un plugin nuevo")
    pn.add_argument("id")
    pn.add_argument("--declarative", action="store_true")
    pn.add_argument("--plugins-dir", type=Path)
    pn.set_defaults(fn=cmd_plugin_new)

    sub.add_parser("version", help="versión").set_defaults(fn=cmd_version)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())

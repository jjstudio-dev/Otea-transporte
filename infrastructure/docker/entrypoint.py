"""Arranque del contenedor: prepara /data y /config para PUID:PGID, suelta root y ejecuta el comando.

Sin dependencias ni gosu: en la imagen ya hay Python. Si el contenedor arranca con otro usuario (`user:`), no
cambia nada y solo comprueba que puede escribir.
"""

import os
import sys
from pathlib import Path


def number(name: str, default: int) -> int:
    raw = os.environ.get(name) or str(default)
    if not raw.isdigit():
        sys.exit(f"otea: {name}={raw!r} no es un número")
    return int(raw)


def folders() -> list[Path]:
    config = Path("/config")
    return [Path(os.environ.get("DT_DATA_DIR", "/data")), *([config] if config.is_dir() else [])]


def own(root: Path, uid: int, gid: int) -> None:
    """Cambia el dueño solo donde hace falta y sin seguir enlaces, para no tardar en cada arranque."""
    for path in (root, *root.rglob("*")):
        st = path.lstat()
        if (st.st_uid, st.st_gid) != (uid, gid):
            os.lchown(path, uid, gid)


def main() -> None:
    if os.getuid() == 0:
        uid, gid = number("PUID", 1000), number("PGID", 1000)
        for folder in folders():
            try:
                folder.mkdir(parents=True, exist_ok=True)
                own(folder, uid, gid)
            except OSError as exc:      # NFS o carpeta de solo lectura: puede valer si ya es escribible
                print(f"otea: no puedo cambiar el dueño de {folder}: {exc}", file=sys.stderr)
        if uid:
            os.setgroups([])
            os.setgid(gid)
            os.setuid(uid)
    os.umask(0o077 if os.environ.get("UMASK") is None else int(os.environ["UMASK"], 8))
    for folder in folders():
        if not os.access(folder, os.W_OK | os.X_OK):
            sys.exit(f"otea: el usuario {os.getuid()}:{os.getgid()} no puede escribir en {folder}. "
                     "Revisa PUID y PGID, o da permisos a esa carpeta.")
    if Path("/config").is_dir():
        for name in ("secrets", "plugins"):
            (Path("/config") / name).mkdir(exist_ok=True)
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()

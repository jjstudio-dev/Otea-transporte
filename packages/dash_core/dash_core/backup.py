"""Copias de seguridad y restauración del almacén (E7).

- `make_backup`: copia en caliente a <data_dir>/backups/dash-<fecha>.sqlite3 (SQLite) o .pgdump (PostgreSQL,
  con pg_dump en formato personalizado) y rotación (se guardan `keep`).
- `restore_backup`: solo SQLite. Comprueba la copia, aparta la base actual (.pre-restore-<fecha>) y pone la
  copia en su lugar, con el servidor parado (`dash-tiempo restore`). En PostgreSQL se restaura con
  `pg_restore --clean --if-exists -d <dsn> <copia>.pgdump`.
"""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from .timeutil import utcnow

PREFIX = "dash-"
SUFFIX = ".sqlite3"
SUFFIXES = {"sqlite": SUFFIX, "postgres": ".pgdump"}


def backups_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "backups"


def list_backups(data_dir: Path, backend: str = "sqlite") -> list[Path]:
    return sorted(backups_dir(data_dir).glob(f"{PREFIX}*{SUFFIXES[backend]}"))


async def make_backup(store, data_dir: Path, *, keep: int = 7) -> dict:
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    target = backups_dir(data_dir) / f"{PREFIX}{stamp}{SUFFIXES[store.backend]}"
    info = await store.backup(target)
    removed = []
    if keep > 0:
        for old in list_backups(data_dir, store.backend)[:-keep]:
            old.unlink(missing_ok=True)
            removed.append(old.name)
    return {**info, "removed": removed}


def check_file(path: Path) -> str:
    with closing(sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)) as c:
        return c.execute("PRAGMA integrity_check").fetchone()[0]


def restore_backup(source: Path, data_dir: Path) -> dict:
    source, data_dir = Path(source), Path(data_dir)
    if not source.is_file():
        raise FileNotFoundError(source)
    status = check_file(source)
    if status != "ok":
        raise RuntimeError(f"La copia está dañada: {status}")
    live = data_dir / "dash.sqlite3"
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    moved = []
    for suffix in ("", "-wal", "-shm"):
        f = live.with_name(live.name + suffix)
        if f.exists():
            dest = f.with_name(f"{f.name}.pre-restore-{stamp}")
            f.replace(dest)
            moved.append(dest.name)
    data_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, live)
    return {"restored": str(live), "from": str(source), "previous": moved}

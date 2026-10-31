"""Caché de teselas en disco (OPS-005): tamaño y barrido LRU con tope.

Las teselas viven en <data_dir>/tiles/<capa>/<tiempo>/<z>/<x>/<y>.tile, con su tipo en `.ctype`.
Cada descarga reescribe el fichero, así que la fecha de modificación indica la última vez que se pidió
al proveedor (atime no es fiable en Windows). El barrido borra las más antiguas hasta bajar del tope.
"""

import os
from pathlib import Path


def _tiles(root: Path):
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(".tile"):
                p = Path(dirpath) / name
                try:
                    st = p.stat()
                except OSError:
                    continue
                yield p, st.st_size, st.st_mtime


def cache_size(root: Path) -> int:
    root = Path(root)
    return sum(size for _, size, _ in _tiles(root)) if root.is_dir() else 0


def sweep(root: Path, max_bytes: int) -> dict:
    """Borra las teselas más antiguas hasta que la caché ocupe como mucho `max_bytes`."""
    root = Path(root)
    if not root.is_dir():
        return {"bytes": 0, "removed": 0, "freed": 0}
    tiles = sorted(_tiles(root), key=lambda t: t[2])
    total = sum(size for _, size, _ in tiles)
    removed = freed = 0
    for path, size, _ in tiles:
        if total <= max_bytes:
            break
        try:
            path.unlink()
            path.with_suffix(".ctype").unlink(missing_ok=True)
        except OSError:
            continue
        total -= size
        freed += size
        removed += 1
    for dirpath, _dirs, _files in os.walk(root, topdown=False):  # carpetas vacías (capa/tiempo/z/x)
        d = Path(dirpath)
        if d != root and not any(d.iterdir()):
            try:
                d.rmdir()
            except OSError:
                pass
    return {"bytes": total, "removed": removed, "freed": freed}

"""Tareas del propio core (E7), comunes a la API (planificador en proceso) y al worker arq.

- `core.backup`: copia diaria del almacén con rotación (`DT_BACKUP_KEEP`, `DT_BACKUP_CRON`). En PostgreSQL,
  solo si hay pg_dump (PATH o `DT_PG_BIN`).
- `core.retention`: cada noche aplica `keep_days` de retention.yaml y el tope de la caché de teselas.
- `core.disk_watch`: cada 15 min mira el disco; publica `disk.state_changed` cuando cambia el estado y,
  por encima de `act_used`, aplica las reglas sacrificables y deja la caché de teselas a la mitad del tope.
- `core.keys`: cada mañana, avisos de caducidad de las API keys de los plugins.
"""

import logging
import shutil
from pathlib import Path

from . import retention, tilecache
from .backup import make_backup
from .disk import disk_state
from .keys import KeysWatch
from .plugins import TaskSpec

log = logging.getLogger("dash_core.coretasks")

RETENTION_CRON = "20 3 * * *"
DISK_WATCH_CRON = "*/15 * * * *"
KEYS_CRON = "0 7 * * *"
GB = 1024 ** 3


def tiles_dir(settings) -> Path:
    return Path(settings.data_dir) / "tiles"


class DiskWatch:
    def __init__(self, settings, store, bus) -> None:
        self.settings, self.store, self.bus = settings, store, bus
        self.state: str | None = None

    async def __call__(self) -> dict:
        cfg = retention.load(self.settings)
        disk = disk_state(self.settings.data_dir, warn_used=cfg.disk_warn_used, act_used=cfg.disk_act_used)
        if disk["state"] != self.state:
            if self.state is not None or disk["state"] != "ok":
                log.warning("disco de datos: %s (%.0f %% usado)", disk["state"], 100 * disk.get("used_ratio", 0))
            self.bus.publish("disk.state_changed", {"from": self.state, "to": disk["state"],
                                                    "used_ratio": disk.get("used_ratio")})
            self.state = disk["state"]
        if disk["state"] in ("act", "critical"):
            removed = await retention.apply(self.store, cfg, emergency=True)
            tiles = tilecache.sweep(tiles_dir(self.settings), int(cfg.tiles_max_gb * GB / 2)) \
                if cfg.tiles_max_gb else None
            log.warning("disco por encima del %.0f %%: purgadas las reglas sacrificables %s; teselas %s",
                        100 * cfg.disk_act_used, removed, tiles)
            return {**disk, "removed": removed, "tiles": tiles}
        return disk


def core_tasks(settings, store, bus, registry=None) -> list[TaskSpec]:
    tasks: list[TaskSpec] = []
    can_dump = settings.storage_backend == "sqlite" or shutil.which("pg_dump") or (
        settings.pg_bin and any((Path(settings.pg_bin) / n).is_file() for n in ("pg_dump", "pg_dump.exe")))
    if can_dump and settings.backup_keep > 0:
        async def backup_task():
            info = await make_backup(store, settings.data_dir, keep=settings.backup_keep)
            log.info("copia de seguridad: %s (%s bytes)", info["path"], info["bytes"])
        tasks.append(TaskSpec("core.backup", backup_task, settings.backup_cron, network="none"))

    async def retention_task() -> dict:
        cfg = retention.load(settings)
        removed = await retention.apply(store, cfg)
        tiles = tilecache.sweep(tiles_dir(settings), int(cfg.tiles_max_gb * GB)) if cfg.tiles_max_gb else None
        log.info("retención (%s): %s; teselas %s", cfg.source, removed, tiles)
        return {"removed": removed, "tiles": tiles}

    tasks.append(TaskSpec("core.retention", retention_task, RETENTION_CRON, network="none"))
    tasks.append(TaskSpec("core.disk_watch", DiskWatch(settings, store, bus), DISK_WATCH_CRON,
                          run_on_start=True, network="none"))
    if registry is not None:
        tasks.append(TaskSpec("core.keys", KeysWatch(registry, store), KEYS_CRON, run_on_start=True, network="none"))
    return tasks

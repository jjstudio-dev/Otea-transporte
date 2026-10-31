"""Logs (E7): texto legible en dev o JSON por línea (para Docker/Synology), con rotación opcional a fichero."""

import json
import logging
import logging.handlers
from pathlib import Path

TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S") + f".{int(record.msecs):03d}",
               "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        for key in ("trace_id", "plugin", "task"):
            if hasattr(record, key):
                out[key] = getattr(record, key)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False)


def configure(log_format: str = "text", log_file: Path | None = None, level: str = "INFO", *,
              max_bytes: int = 10 * 1024 * 1024, backups: int = 5) -> None:
    """Sustituye los manejadores propios (idempotente): consola y, si se indica, fichero rotado."""
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        if getattr(h, "_dash_tiempo", False):
            root.removeHandler(h)
    formatter = JsonFormatter() if log_format == "json" else logging.Formatter(TEXT_FORMAT)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(log_file, maxBytes=max_bytes, backupCount=backups,
                                                             encoding="utf-8"))
    for h in handlers:
        h.setFormatter(formatter)
        h._dash_tiempo = True  # type: ignore[attr-defined]
        root.addHandler(h)

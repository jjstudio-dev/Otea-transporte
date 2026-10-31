"""Configuración compartida de las herramientas de la edición Pages (infrastructure/pages/)."""

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PAGES_DIR = ROOT / "infrastructure" / "pages"


def _private_privacy() -> dict:
    """Lugares personales a proteger: secreto OTEA_PRIVACY (Actions) o privacy.local.yaml (ignorado por git)."""
    text = os.environ.get("OTEA_PRIVACY", "").strip()
    local = PAGES_DIR / "privacy.local.yaml"
    if not text and local.exists():
        text = local.read_text(encoding="utf-8")
    return (yaml.safe_load(text) or {}).get("privacy", {}) if text else {}


def load_config(path: Path | None = None) -> dict:
    cfg = yaml.safe_load((path or PAGES_DIR / "pages.yaml").read_text(encoding="utf-8"))
    if path is None:
        cfg["privacy"] = {**(cfg.get("privacy") or {}), **_private_privacy()}
    return cfg


def load_cities(path: Path | None = None) -> dict:
    return yaml.safe_load((path or PAGES_DIR / "ciudades.yaml").read_text(encoding="utf-8"))

"""Where GrabTube keeps persistent data. Never inside PyInstaller's temp dir."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .config import settings


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _data_dir() -> Path:
    override = os.environ.get("GRABTUBE_DATA_DIR")
    if override:
        p = Path(override).expanduser()
    elif _frozen():
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        elif sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        p = base / "GrabTube"
    else:
        p = Path(__file__).resolve().parent.parent / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _cache_dir() -> Path:
    raw = Path(settings.download_dir).expanduser()
    if raw.is_absolute():
        p = raw
    elif _frozen():
        p = DATA_DIR / "cache"
    else:
        p = Path(__file__).resolve().parents[2] / raw
    p.mkdir(parents=True, exist_ok=True)
    return p


DATA_DIR = _data_dir()
CACHE_DIR = _cache_dir()

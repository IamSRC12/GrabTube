# backend/app/paths.py
from __future__ import annotations

import os
import platform
import re
from pathlib import Path

ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
MAX_STEM = 120  # leaves room for suffix + directory within Windows MAX_PATH


def sanitize_filename(name: str, fallback: str = "download") -> str:
    """Make a filename safe on Windows, macOS and Linux."""
    name = (name or "").strip().replace("\n", " ").replace("\r", " ")
    name = ILLEGAL.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        return fallback

    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.upper() in RESERVED:
        stem = f"_{stem}"
    if len(stem) > MAX_STEM:
        stem = stem[:MAX_STEM].rstrip(" .")
    return f"{stem}.{ext}" if ext else stem


def long_path(p: Path) -> Path:
    """Opt into Windows extended-length paths for deep OneDrive folders."""
    if platform.system() != "Windows":
        return p
    s = str(p.resolve())
    if len(s) > 240 and not s.startswith("\\\\?\\"):
        return Path(f"\\\\?\\{s}")
    return p


def safe_join(base: Path, filename: str) -> Path:
    """Join, guaranteeing the result stays inside `base`."""
    base_resolved = base.resolve()
    target = (base_resolved / sanitize_filename(filename)).resolve()
    if base_resolved != target and base_resolved not in target.parents:
        raise ValueError("Resolved path escapes the destination directory")
    return target


def unique_path(target: Path) -> Path:
    """Never silently overwrite: file.mp4 -> file (2).mp4."""
    if not target.exists():
        return target
    stem, suffix, parent = target.stem, target.suffix, target.parent
    for n in range(2, 1000):
        candidate = parent / f"{stem} ({n}){suffix}"
        if not candidate.exists():
            return candidate
    raise OSError("Could not find a free filename after 999 attempts")


def validate_directory(raw: str) -> tuple[bool, str, str | None]:
    """Returns (ok, resolved_path, error)."""
    try:
        path = Path(raw).expanduser()
    except (OSError, ValueError) as exc:
        return False, raw, f"Invalid path: {exc}"

    if not path.is_absolute():
        return False, raw, "Please provide a full absolute path."

    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return False, str(path), f"Could not create folder: {exc.strerror or exc}"

    if not os.access(path, os.W_OK):
        return False, str(path), "Folder exists but is not writable."

    return True, str(path.resolve()), None
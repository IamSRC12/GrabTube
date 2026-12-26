"""User-chosen download folder + moving finished files into it."""
from __future__ import annotations

import shutil
from pathlib import Path

from .appdirs import CACHE_DIR, DATA_DIR
from .paths import long_path, safe_join, unique_path, validate_directory

_DIR_FILE = DATA_DIR / "download_dir.txt"
_HEADROOM = 16 * 1024 * 1024


def get_download_dir() -> str | None:
    try:
        raw = _DIR_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return raw or None


def set_download_dir(raw: str | None) -> str | None:
    """Validate + persist. Empty clears. Raises ValueError with a user-facing message."""
    path = (raw or "").strip().strip('"').strip("'")
    if not path:
        _DIR_FILE.unlink(missing_ok=True)
        return None
    ok, resolved, err = validate_directory(path)
    if not ok:
        raise ValueError(err or "That folder can't be used.")
    _DIR_FILE.write_text(resolved, encoding="utf-8")
    return resolved


def in_cache(path: str | Path) -> bool:
    try:
        p, base = Path(path).resolve(), CACHE_DIR.resolve()
        return p == base or base in p.parents
    except OSError:
        return False


def deliver(src: Path, title: str, directory: str | None = None, overwrite: bool = False) -> Path | None:
    """Put a finished file into the user's folder as '<Title>.<ext>'.
    Moves out of the cache, copies otherwise. Returns None if no folder is set."""
    target_dir = directory or get_download_dir()
    if not target_dir:
        return None
    root = Path(target_dir)
    root.mkdir(parents=True, exist_ok=True)
    target = safe_join(root, f"{(title or 'download').strip()}{src.suffix}")
    dest = target if overwrite else unique_path(target)
    size = src.stat().st_size
    free = shutil.disk_usage(root).free
    if free < size + _HEADROOM:
        raise OSError(f"Not enough free space: need {size / 1e6:.1f} MB, have {free / 1e6:.1f} MB")
    if overwrite and dest.exists() and dest.resolve() != src.resolve():
        dest.unlink(missing_ok=True)
    if in_cache(src):
        shutil.move(str(long_path(src)), str(long_path(dest)))
    else:
        shutil.copy2(long_path(src), long_path(dest))
    return dest

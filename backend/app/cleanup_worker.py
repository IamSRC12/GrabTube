"""Scheduled cleanup: auto-purge files from disk after 2 hours (env-tunable)."""
from __future__ import annotations

import asyncio
import datetime
import logging
import time
from pathlib import Path

from sqlmodel import select

log = logging.getLogger("grabtube.cleanup")


def purge_once(download_dir: Path, ttl_hours: float) -> int:
    from .db import session
    from .models import Job

    cutoff = time.time() - ttl_hours * 3600
    removed = 0
    try:
        for p in download_dir.glob("*"):
            try:
                if p.is_file() and p.stat().st_mtime < cutoff:
                    p.unlink()
                    removed += 1
            except OSError:
                continue
    except OSError:
        pass
    try:
        with session() as s:
            for job in s.exec(select(Job)).all():
                if job.filepath:
                    try:
                        if not Path(job.filepath).exists():
                            job.filepath = ""
                            s.add(job)
                    except OSError:
                        pass
            s.commit()
    except Exception as exc:  # cleanup must never crash the app
        log.warning("cleanup db pass failed: %s", exc)
    return removed


async def cleanup_loop(download_dir: Path, ttl_hours: float, interval: int = 900) -> None:
    while True:
        try:
            n = await asyncio.to_thread(purge_once, download_dir, ttl_hours)
            if n:
                log.info("purged %d expired file(s)", n)
        except Exception as exc:  # noqa: BLE001
            log.warning("cleanup loop error: %s", exc)
        await asyncio.sleep(interval)


def main() -> None:
    """Standalone entrypoint for the docker `worker` service."""
    import datetime as _dt

    from .config import settings
    from .db import init_db
    from .downloader import DOWNLOAD_DIR

    logging.basicConfig(level=logging.INFO)
    init_db()
    log.info("cleanup worker started, ttl=%sh dir=%s", settings.file_ttl_hours, DOWNLOAD_DIR)
    while True:
        n = purge_once(DOWNLOAD_DIR, settings.file_ttl_hours)
        log.info("%s purge pass: removed %d", _dt.datetime.now().isoformat(timespec="seconds"), n)
        time.sleep(900)


if __name__ == "__main__":
    main()

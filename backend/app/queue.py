"""Job queue with live-resizable concurrency.

Why not Celery: single host, 1-6 parallel downloads, and yt-dlp progress hooks
need in-process callbacks fanned out over one WebSocket. Every public method
must be called on the event-loop thread (all endpoints using it are async).
"""
from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any

from sqlmodel import col, select

from . import storage
from .config import settings
from .db import session
from .downloader import DOWNLOAD_DIR, CancelledError, download_job_file
from .models import Job, utcnow

ACTIVE = ("downloading", "merging", "transcoding")
PENDING = ("queued", "paused")
TERMINAL = ("done", "error", "cancelled")


class JobManager:
    def __init__(self, max_concurrency: int = 3) -> None:
        self.max_concurrency = max(1, min(6, max_concurrency))
        self.loop: asyncio.AbstractEventLoop | None = None
        self._cond = asyncio.Condition()
        self._running = 0
        self._active: set[str] = set()
        self.tasks: dict[str, Any] = {}
        self.pause_events: dict[str, threading.Event] = {}
        self.cancel_flags: dict[str, dict[str, bool]] = {}
        self.subscribers: set[asyncio.Queue] = set()
        self.live: dict[str, dict[str, Any]] = {}
        self._stage: dict[str, str] = {}
        self._snap: dict[str, dict[str, Any]] = {}
        self._last_emit: dict[str, float] = {}
        self._last_persist: dict[str, float] = {}

    # ---------- plumbing ----------
    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def _spawn(self, coro):
        try:
            return asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            if self.loop is None:
                coro.close()
                return None
            return asyncio.run_coroutine_threadsafe(coro, self.loop)

    async def _notify(self) -> None:
        async with self._cond:
            self._cond.notify_all()

    def _wake(self) -> None:
        self._spawn(self._notify())

    def set_concurrency(self, n: int) -> None:
        self.max_concurrency = max(1, min(6, int(n)))
        self._wake()  # takes effect immediately, also for waiting jobs

    def broadcast(self, payload: dict) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:  # drop the oldest, never the newest status
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass

    @staticmethod
    def _base_payload(job: Job) -> dict[str, Any]:
        return {
            "job_id": job.id, "id": job.id, "url": job.url, "title": job.title,
            "thumbnail": job.thumbnail, "kind": job.kind, "quality": job.quality,
            "status": job.status, "stage": job.stage, "percent": job.percent,
            "speed": None, "eta": None, "filesize": job.filesize,
            "saved_path": job.saved_path, "error": job.error, "video_only": job.video_only,
        }

    def payload(self, job: Job) -> dict[str, Any]:
        base = self._base_payload(job)
        self._snap[job.id] = base
        live = self.live.get(job.id)
        if live and job.status in ACTIVE + ("paused",):
            return {**base, **live}
        return base

    def snapshot(self) -> list[dict[str, Any]]:
        return [self.payload(j) for j in self.list_jobs()]

    def _update(self, job_id: str, emit: bool = True, **fields) -> Job | None:
        with session() as s:
            job = s.get(Job, job_id)
            if not job:
                return None
            for k, v in fields.items():
                setattr(job, k, v)
            try:
                job.percent = max(0.0, min(100.0, float(job.percent or 0.0)))
            except (TypeError, ValueError):
                job.percent = 0.0
            if job.status == "done":
                job.percent, job.speed, job.eta = 100.0, "", ""  # never None: NOT NULL cols
            job.updated_at = utcnow()
            s.add(job)
            s.commit()
            s.refresh(job)
        if emit:
            self.broadcast(self.payload(job))
        else:
            self._snap[job.id] = self._base_payload(job)
        return job

    def get(self, job_id: str) -> Job | None:
        with session() as s:
            return s.get(Job, job_id)

    def list_jobs(self) -> list[Job]:
        with session() as s:
            return list(s.exec(select(Job).order_by(Job.created_at)).all())

    # ---------- progress (runs on the loop via call_soon_threadsafe) ----------
    def _progress(self, job_id: str, p: dict[str, Any]) -> None:
        ev = self.pause_events.get(job_id)
        if job_id not in self._active or (ev and not ev.is_set()) or self.cancel_flags.get(job_id, {}).get("cancelled"):
            return
        live = self.live.setdefault(job_id, {})
        if p.get("percent") is not None:
            try:
                live["percent"] = max(0.0, min(100.0, float(p["percent"])))
            except (TypeError, ValueError):
                pass
        for k in ("speed", "eta", "downloaded_bytes", "total_bytes"):
            if k in p:
                live[k] = p[k]
        stage = p.get("stage") or "downloading"
        now = time.monotonic()
        if stage != self._stage.get(job_id):
            self._stage[job_id] = stage
            if stage != "downloading":
                live.update(speed=None, eta=None)
            self._last_emit[job_id] = self._last_persist[job_id] = now
            self._update(job_id, status=stage if stage in ACTIVE else "downloading", stage=stage, percent=live.get("percent", 0.0))
            return
        if now - self._last_persist.get(job_id, 0.0) >= 3.0:
            self._last_persist[job_id] = now
            self._update(job_id, emit=False, percent=live.get("percent", 0.0))
        if now - self._last_emit.get(job_id, 0.0) >= 0.25:
            self._last_emit[job_id] = now
            base = self._snap.get(job_id)
            if base is None:
                job = self.get(job_id)
                if not job:
                    return
                base = self._snap[job_id] = self._base_payload(job)
            self.broadcast({**base, **live})

    # ---------- concurrency gate ----------
    async def _acquire(self, job_id: str) -> bool:
        ev, flags = self.pause_events[job_id], self.cancel_flags[job_id]
        async with self._cond:
            await self._cond.wait_for(
                lambda: flags["cancelled"] or (ev.is_set() and self._running < self.max_concurrency)
            )
            if flags["cancelled"]:
                return False
            self._running += 1
            return True

    async def _release(self) -> None:
        async with self._cond:
            self._running = max(0, self._running - 1)
            self._cond.notify_all()

    @staticmethod
    def _purge_partials(job_id: str) -> None:
        for p in DOWNLOAD_DIR.glob(f"{job_id}.*"):
            try:
                p.unlink()
            except OSError:
                pass

    # ---------- lifecycle ----------
    def enqueue(self, job_id: str) -> None:
        t = self.tasks.get(job_id)
        if t is not None and not t.done():
            return
        ev = threading.Event()
        ev.set()
        self.pause_events[job_id] = ev
        self.cancel_flags[job_id] = {"cancelled": False}
        self.live.pop(job_id, None)
        self._stage.pop(job_id, None)
        self._update(job_id, status="queued", stage="queued", percent=0.0, error="", speed="", eta="")
        self.tasks[job_id] = self._spawn(self._run(job_id))

    async def _run(self, job_id: str) -> None:
        flags = self.cancel_flags[job_id]
        ev = self.pause_events[job_id]
        if not await self._acquire(job_id):
            return
        self._active.add(job_id)
        try:
            job = self.get(job_id)
            if not job or job.status == "cancelled" or flags["cancelled"]:
                return
            snap = {k: getattr(job, k) for k in ("url", "kind", "quality", "audio_bitrate", "title", "clip_start", "clip_end", "video_only")}
            loop = asyncio.get_running_loop()

            def cb(p: dict[str, Any]) -> None:
                loop.call_soon_threadsafe(self._progress, job_id, p)

            self._update(job_id, status="downloading", stage="downloading", percent=0.0, error="")
            try:
                result = await asyncio.to_thread(
                    download_job_file, job_id, snap["url"], snap["kind"], snap["quality"], snap["audio_bitrate"],
                    cb, ev, flags, 3, snap["clip_start"], snap["clip_end"], bool(snap["video_only"]),
                )
            except CancelledError:
                self._purge_partials(job_id)
                self._update(job_id, status="cancelled", stage="cancelled", speed="", eta="")
                return
            except Exception as exc:  # message is already user-friendly
                self._update(job_id, status="error", stage="error", error=str(exc)[:300],
                             attempts=(job.attempts or 0) + 1, speed="", eta="")
                return
            if flags["cancelled"]:  # cancelled during ffmpeg merge (no hooks fire there)
                self._purge_partials(job_id)
                self._update(job_id, status="cancelled", stage="cancelled", speed="", eta="")
                return

            src = Path(result["filepath"])
            saved, note = "", ""
            try:
                dest = await asyncio.to_thread(storage.deliver, src, snap["title"])
                saved = str(dest) if dest else ""
            except Exception as exc:  # noqa: BLE001
                note = f"Downloaded, but saving to your folder failed: {exc}"
            final = Path(saved) if saved else src
            self._update(job_id, status="done", stage="done", filepath=str(final), saved_path=saved,
                         filesize=final.stat().st_size if final.exists() else result["filesize"], error=note[:300])
        finally:
            self._active.discard(job_id)
            self.live.pop(job_id, None)
            await self._release()

    def pause(self, job_id: str) -> None:
        self.pause_events.setdefault(job_id, threading.Event()).clear()
        self._update(job_id, status="paused")

    def resume(self, job_id: str) -> None:
        t = self.tasks.get(job_id)
        if t is None or t.done():  # e.g. paused before an app restart
            self.enqueue(job_id)
            return
        self.pause_events.setdefault(job_id, threading.Event()).set()
        self._wake()
        status = self._stage.get(job_id, "downloading") if job_id in self._active else "queued"
        self._update(job_id, status=status if status in ACTIVE + ("queued",) else "downloading")

    def cancel(self, job_id: str) -> None:
        self.cancel_flags.setdefault(job_id, {"cancelled": False})["cancelled"] = True
        self.pause_events.setdefault(job_id, threading.Event()).set()  # release a paused hook
        self._wake()
        self.live.pop(job_id, None)
        self._update(job_id, status="cancelled", stage="cancelled", speed="", eta="")

    def retry(self, job_id: str) -> None:
        self._purge_partials(job_id)
        self._update(job_id, emit=False, attempts=0)
        self.enqueue(job_id)

    def remove(self, job_id: str) -> None:
        job = self.get(job_id)
        if not job:
            return
        if job.status not in TERMINAL:
            self.cancel(job_id)
        with session() as s:
            j = s.get(Job, job_id)
            if j:
                if j.filepath and storage.in_cache(j.filepath):  # never delete the user's saved copy
                    Path(j.filepath).unlink(missing_ok=True)
                s.delete(j)
                s.commit()
        for d in (self.tasks, self.live, self._snap, self._stage, self._last_emit, self._last_persist):
            d.pop(job_id, None)
        self.broadcast({"job_id": job_id, "removed": True})

    def control(self, action: str) -> None:
        for j in self.list_jobs():
            if action == "start_all":
                t = self.tasks.get(j.id)
                if j.status == "paused":
                    self.resume(j.id)
                elif j.status in ("error", "cancelled"):
                    self.retry(j.id)
                elif j.status == "queued" and (t is None or t.done()):
                    self.enqueue(j.id)
            elif action == "pause_all" and j.status in ("queued",) + ACTIVE:
                self.pause(j.id)
            elif action == "cancel_all" and j.status in PENDING + ACTIVE:
                self.cancel(j.id)
            elif action == "clear_completed" and j.status in TERMINAL:
                self.remove(j.id)

    def recover(self) -> None:
        """Called once at startup: nothing can be 'downloading' after a restart."""
        for j in self.list_jobs():
            if j.status in ACTIVE:
                self._update(j.id, emit=False, status="error", stage="error", speed="", eta="",
                             error="Interrupted when GrabTube closed. Click retry.")
            elif j.status == "queued":
                self.enqueue(j.id)


manager = JobManager(max_concurrency=settings.default_concurrency)

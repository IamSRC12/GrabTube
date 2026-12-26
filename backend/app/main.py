"""GrabTube API: probe, batch jobs, live progress (WS + SSE fallback), delivery."""
from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import struct
import sys
import time
import zlib
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from sqlmodel import select

from . import storage
from .agent import agent_app
from .cleanup_worker import cleanup_loop
from .config import settings
from .db import init_db, session
from .downloader import COOKIE_FILE, DOWNLOAD_DIR, probe_url, validate_clip
from .extract import extract_supported_urls
from .models import Job
from .paths import validate_directory
from .queue import manager
from .schemas import (
    AutoSaveJobResult, AutoSaveRequest, AutoSaveResponse, ControlIn, CookiesIn, DownloadDirIn,
    DownloadDirOut, ExtractUrlsRequest, ExtractUrlsResponse, JobRead, JobsCreate, ProbeErrorItem,
    ProbeItem, ProbeRequest, ProbeResponse, SettingsIn, SettingsOut, ValidateDirRequest,
)
from .security import RateLimiter, sanitize_filename, sign_job, validate_public_url, verify_job_token


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
                           "logger": record.name, "msg": record.getMessage()})


_handler = logging.StreamHandler()
_handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[_handler])
log = logging.getLogger("grabtube.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    manager.bind_loop(asyncio.get_running_loop())
    manager.recover()
    task = asyncio.create_task(cleanup_loop(DOWNLOAD_DIR, settings.file_ttl_hours))
    yield
    task.cancel()


app = FastAPI(title="GrabTube", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5001",
        "http://127.0.0.1:5001",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

# Mount the AI agent sub-app so all its /agent/* routes are also reachable on
# the main port (useful during development and for the web / Docker mode).
app.mount("/agent", agent_app)

limiter = RateLimiter(settings.rate_limit_per_minute)
_LIMITED = {"/api/probe", "/api/extract-urls", "/api/jobs"}


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    # Only limit the expensive endpoints, so the UI's own polling/actions never get blocked.
    if request.method == "POST" and request.url.path in _LIMITED:
        ip = request.client.host if request.client else "unknown"
        if not limiter.check(ip):
            return JSONResponse({"detail": "Rate limit exceeded. Slow down."}, status_code=429)
    return await call_next(request)


def to_read(j: Job) -> JobRead:
    return JobRead(**{f: getattr(j, f) for f in JobRead.model_fields})


# ---------- health / settings ----------
@app.get("/api/health")
def health() -> dict[str, Any]:
    jobs = manager.list_jobs()
    return {"ok": True, "app": settings.app_name, "jobs": len(jobs),
            "active": sum(1 for j in jobs if j.status in ("downloading", "merging", "transcoding"))}


@app.get("/api/settings", response_model=SettingsOut)
def get_settings() -> SettingsOut:
    return SettingsOut(concurrency=manager.max_concurrency, max_urls=settings.max_urls_per_batch)


@app.put("/api/settings", response_model=SettingsOut)
async def put_settings(body: SettingsIn) -> SettingsOut:
    manager.set_concurrency(body.concurrency)
    return SettingsOut(concurrency=manager.max_concurrency, max_urls=settings.max_urls_per_batch)


# ---------- cookies ----------
@app.get("/api/cookies")
def cookies_status() -> dict:
    try:
        size = COOKIE_FILE.stat().st_size
        return {"present": size > 0, "size": size}
    except OSError:
        return {"present": False, "size": 0}


@app.post("/api/cookies")
def save_cookies(body: CookiesIn) -> dict:
    text = (body.cookies or "").strip()
    if len(text) < 50 or "\n" not in text:
        raise HTTPException(400, "Paste a full Netscape cookies.txt export.")
    COOKIE_FILE.write_text(text + "\n", encoding="utf-8")
    return {"present": True, "size": len(text)}


@app.delete("/api/cookies")
def delete_cookies() -> dict:
    COOKIE_FILE.unlink(missing_ok=True)
    return {"present": False, "size": 0}


# ---------- download folder ----------
@app.get("/api/download-dir", response_model=DownloadDirOut)
def get_download_dir() -> DownloadDirOut:
    return DownloadDirOut(path=storage.get_download_dir())


@app.post("/api/download-dir", response_model=DownloadDirOut)
def set_download_dir(body: DownloadDirIn) -> DownloadDirOut:
    try:
        return DownloadDirOut(path=storage.set_download_dir(body.path))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/validate-dir")
def validate_dir(req: ValidateDirRequest) -> dict[str, Any]:
    import shutil

    ok, resolved, error = validate_directory(req.path.strip().strip('"'))
    payload: dict[str, Any] = {"ok": ok, "path": resolved}
    if error:
        payload["error"] = error
    if ok:
        payload["free_bytes"] = shutil.disk_usage(resolved).free
    return payload


@app.post("/api/auto-save", response_model=AutoSaveResponse)
async def auto_save(req: AutoSaveRequest) -> AutoSaveResponse:
    raw = (req.directory or storage.get_download_dir() or "").strip()
    if not raw:
        return AutoSaveResponse(ok=False, directory="", saved_count=0, failed_count=0, results=[],
                                message="Choose a download folder first.")
    ok, directory, err = validate_directory(raw)
    if not ok:
        return AutoSaveResponse(ok=False, directory=directory, saved_count=0, failed_count=0, results=[], message=err)

    ids = req.job_ids or [j.id for j in manager.list_jobs() if j.status == "done"]
    results: list[AutoSaveJobResult] = []
    for jid in ids:
        job = manager.get(jid)
        if not job or job.status != "done":
            results.append(AutoSaveJobResult(job_id=jid, saved=False, error="Not a finished download."))
            continue
        src = Path(job.filepath) if job.filepath else None
        if not src or not src.is_file():
            results.append(AutoSaveJobResult(job_id=jid, saved=False,
                                             error="File no longer exists (cleaned up after the retention period)."))
            continue
        if src.parent.resolve() == Path(directory).resolve():
            results.append(AutoSaveJobResult(job_id=jid, saved=True, source=str(src), destination=str(src), bytes_copied=0))
            continue
        try:
            dest = await asyncio.to_thread(storage.deliver, src, job.title, directory, req.overwrite)
        except (OSError, ValueError) as exc:
            results.append(AutoSaveJobResult(job_id=jid, saved=False, source=str(src), error=str(exc)))
            continue
        if dest:
            manager._update(jid, filepath=str(dest), saved_path=str(dest), error="")
            results.append(AutoSaveJobResult(job_id=jid, saved=True, source=str(src), destination=str(dest),
                                             bytes_copied=dest.stat().st_size))

    saved = sum(1 for r in results if r.saved)
    failed = len(results) - saved
    return AutoSaveResponse(ok=failed == 0 and saved > 0, directory=directory, saved_count=saved,
                            failed_count=failed, results=results,
                            message=f"Saved {saved} file(s)." if not failed else f"Saved {saved}, failed {failed}.")


# ---------- link extraction ----------
@app.post("/api/extract-urls", response_model=ExtractUrlsResponse)
async def extract_urls(body: ExtractUrlsRequest) -> ExtractUrlsResponse:
    groq_key = os.getenv("GROQ_API_KEY", "") or settings.groq_api_key
    urls, source = await extract_supported_urls(body.text, groq_key, settings.groq_model)
    limited = urls[: settings.max_urls_per_batch]
    return ExtractUrlsResponse(urls=limited, count=len(limited), total=len(urls), source=source)


# ---------- probe ----------
@app.post("/api/probe", response_model=ProbeResponse)
async def probe(body: ProbeRequest) -> ProbeResponse:
    urls = list(dict.fromkeys(u.strip() for u in body.urls if u and u.strip()))[: settings.max_urls_per_batch]
    items: list[ProbeItem] = []
    errors: list[ProbeErrorItem] = []

    async def one(url: str):
        try:
            await asyncio.to_thread(validate_public_url, url)
        except ValueError as exc:
            return url, [], str(exc)
        found, err = await asyncio.to_thread(probe_url, url)
        return url, found, err

    for url, found, err in await asyncio.gather(*(one(u) for u in urls)):  # parallel, order kept
        if err and not found:
            errors.append(ProbeErrorItem(url=url, message=err))
        items.extend(ProbeItem(**f) for f in found)
    return ProbeResponse(items=items, errors=errors)


# ---------- jobs ----------
@app.post("/api/jobs", response_model=list[JobRead])
async def create_jobs(body: JobsCreate) -> list[JobRead]:
    if len(body.items) > settings.max_urls_per_batch:
        raise HTTPException(400, f"Max {settings.max_urls_per_batch} URLs per batch.")
    for it in body.items:
        try:
            await asyncio.to_thread(validate_public_url, it.url)
        except ValueError as exc:
            raise HTTPException(400, f"Rejected URL {it.url}: {exc}")
    out: list[JobRead] = []
    with session() as s:
        for it in body.items:
            try:
                cs, ce = validate_clip(it.clip_start, it.clip_end, it.duration)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            job = Job(url=it.url, video_id=it.video_id, title=it.title or "Untitled", uploader=it.uploader,
                      duration=it.duration, thumbnail=it.thumbnail,
                      kind=it.kind if it.kind in ("video", "audio") else "video",
                      quality=it.quality, audio_bitrate=it.audio_bitrate,
                      video_only=bool(it.video_only) and it.kind == "video",
                      clip_start=cs, clip_end=ce)
            s.add(job)
            s.commit()
            s.refresh(job)
            out.append(to_read(job))
    for j in out:
        manager.enqueue(j.id)
    return out


@app.get("/api/jobs", response_model=list[JobRead])
def list_jobs() -> list[JobRead]:
    return [to_read(j) for j in manager.list_jobs()]


@app.post("/api/jobs/control")
async def control(body: ControlIn) -> dict:
    if body.action not in ("start_all", "pause_all", "cancel_all", "clear_completed"):
        raise HTTPException(400, "Unknown action.")
    manager.control(body.action)
    return {"ok": True}


@app.get("/api/jobs/{job_id}", response_model=JobRead)
def get_job(job_id: str) -> JobRead:
    job = manager.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return to_read(job)


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str) -> dict:
    manager.remove(job_id)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/{action}", response_model=JobRead)
async def job_action(job_id: str, action: str) -> JobRead:
    if action not in ("pause", "resume", "cancel", "retry"):
        raise HTTPException(400, "Unknown action.")
    if not manager.get(job_id):
        raise HTTPException(404, "Job not found.")
    getattr(manager, action)(job_id)
    return get_job(job_id)


# ---------- delivery ----------
@app.get("/api/download-token/{job_id}")
def download_token(job_id: str) -> dict:
    job = manager.get(job_id)
    if not job or job.status != "done" or not job.filepath:
        raise HTTPException(404, "File not ready.")
    return {"token": sign_job(job_id), "expires_in": settings.token_ttl_seconds}


@app.get("/api/download/{job_id}")
def download(job_id: str, token: str = Query(...)) -> FileResponse:
    if verify_job_token(token) != job_id:
        raise HTTPException(403, "Invalid or expired download link.")
    job = manager.get(job_id)
    if not job or job.status != "done" or not job.filepath or not Path(job.filepath).exists():
        raise HTTPException(404, "File not found (it may have expired).")
    path = Path(job.filepath)
    media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(str(path), media_type=media, filename=f"{sanitize_filename(job.title)}{path.suffix}")


def _iter_stored_zip(files: list[tuple[str, Path]]):
    """Streamed ZIP (stored). Fixed: central directory now points at each LOCAL HEADER."""
    offset = 0
    central: list[bytes] = []
    for arcname, path in files:
        name = arcname.encode("utf-8")
        size = path.stat().st_size
        crc = 0
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                crc = zlib.crc32(chunk, crc)
        crc &= 0xFFFFFFFF
        local_offset = offset
        header = struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0x0800, 0, 0, 0x21, crc, size, size, len(name), 0)
        yield header + name
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                yield chunk
        offset += len(header) + len(name) + size
        central.append(struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 20, 0x0800, 0, 0, 0x21,
                                   crc, size, size, len(name), 0, 0, 0, 0, 0, local_offset) + name)
    blob = b"".join(central)
    yield blob
    yield struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, len(central), len(central), len(blob), offset, 0)


@app.post("/api/zip")
def download_zip(body: dict) -> StreamingResponse:
    ids = body.get("job_ids", [])
    if not isinstance(ids, list) or not (2 <= len(ids) <= 200):
        raise HTTPException(400, "ZIP needs 2 or more finished files.")
    files: list[tuple[str, Path]] = []
    used: set[str] = set()
    for jid in ids:
        job = manager.get(str(jid))
        if job and job.status == "done" and job.filepath and Path(job.filepath).exists():
            p = Path(job.filepath)
            name, n = f"{sanitize_filename(job.title)}{p.suffix}", 2
            while name in used:
                name, n = f"{sanitize_filename(job.title)} ({n}){p.suffix}", n + 1
            used.add(name)
            files.append((name, p))
    if len(files) < 2:
        raise HTTPException(404, "Not enough finished files for a ZIP.")
    return StreamingResponse(_iter_stored_zip(files), media_type="application/zip",
                             headers={"Content-Disposition": 'attachment; filename="grabtube.zip"'})


# ---------- live progress ----------
@app.websocket("/ws/jobs")
async def ws_jobs(ws: WebSocket):
    await ws.accept()
    q: asyncio.Queue = asyncio.Queue(maxsize=500)
    manager.subscribers.add(q)
    try:
        await ws.send_json(manager.snapshot())
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), timeout=20)
            except asyncio.TimeoutError:
                msg = {"ping": True}
            await ws.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        manager.subscribers.discard(q)


async def _sse_gen():
    yield ": connected\n\n"
    last, last_sent = "", 0.0
    while True:
        payload = json.dumps(manager.snapshot(), default=str)
        now = time.monotonic()
        if payload != last or now - last_sent > 15:
            last, last_sent = payload, now
            yield f"data: {payload}\n\n"
        await asyncio.sleep(1)


@app.get("/api/events")
@app.get("/api/jobs-stream")
async def sse_events() -> StreamingResponse:
    return StreamingResponse(_sse_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- built frontend + SPA fallback (must stay last) ----------
def _get_dist_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "frontend" / "dist"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2] / "frontend" / "dist"


DIST = _get_dist_path()
if DIST.exists():
    from fastapi.staticfiles import StaticFiles

    if (DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(str(DIST / "index.html"), headers={"Cache-Control": "no-cache"})

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith(("api/", "ws/")):
            raise HTTPException(404)
        candidate = (DIST / path).resolve()
        if path and candidate.is_file() and DIST.resolve() in candidate.parents:
            return FileResponse(str(candidate))
        return FileResponse(str(DIST / "index.html"), headers={"Cache-Control": "no-cache"})

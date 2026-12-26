"""
AI Agent Interface — GrabTube
==============================
A dedicated FastAPI sub-application that an external AI harness can call
programmatically.  It is mounted at ``/agent`` inside the main app AND also
exposed on a second, **fixed** uvicorn listener (AI_AGENT_PORT, default 5001)
started by desktop.py so the harness always knows where to reach it.

Security model
--------------
* Listens on ``127.0.0.1`` only — never reachable from the network.
* Optional shared-secret header (``X-Agent-Token``) enforced when
  ``AI_AGENT_SECRET`` is set in ``.env``.  Leave the env-var empty to run
  without authentication (fine for local-only use).

Endpoints
---------
GET  /agent/health
    Returns {"ok": True, ...} so the harness can poll readiness.

POST /agent/download
    Accepts JSON: {"url": "...", "kind": "video"|"audio", "quality": "1080p",
                   "audio_bitrate": "192", "probe": true}
    * When ``probe=true`` (default) the endpoint runs yt-dlp's probe step and
      fills in title/duration/thumbnail automatically — exactly as if a human
      had pasted the URL and clicked "Download".
    * When ``probe=false`` (fast path) it skips the probe and enqueues the URL
      immediately with the supplied (or default) metadata.
    Returns {"status": "queued", "job_id": "...", "title": "...", ...}

GET  /agent/jobs
    Returns the current queue snapshot so the harness can monitor all jobs.

GET  /agent/status/{job_id}
    Returns the live status of a single job.

POST /agent/cancel/{job_id}
    Cancels a running or queued job.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import select

from .config import settings
from .db import init_db, session
from .downloader import DOWNLOAD_DIR, probe_url, validate_clip
from .models import Job
from .queue import manager
from .schemas import JobRead
from .security import validate_public_url

log = logging.getLogger("grabtube.agent")

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

class AgentDownloadRequest(BaseModel):
    url: str = Field(..., description="Video or playlist URL to download.")
    kind: str = Field("video", description="'video' or 'audio'.")
    quality: str = Field("1080p", description="Quality label, e.g. '1080p', 'Best available'.")
    audio_bitrate: str = Field("192", description="Audio bitrate (kbps) or 'passthrough' for M4A.")
    video_only: bool = Field(False, description="Download video stream without audio (mute).")
    clip_start: float | None = Field(None, description="Trim start in seconds.")
    clip_end: float | None = Field(None, description="Trim end in seconds.")
    probe: bool = Field(True, description="Run yt-dlp probe to resolve metadata. Set false for a fast no-probe enqueue.")
    title: str = Field("", description="Title override (used when probe=false).")
    duration: int = Field(0, description="Duration override in seconds (used when probe=false).")


class AgentJobResponse(BaseModel):
    status: str                # "queued" | "error"
    job_id: str | None = None
    title: str = ""
    url: str = ""
    message: str = ""

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

agent_app = FastAPI(
    title="GrabTube Agent API",
    description="Machine-to-machine interface for GrabTube.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

# Allow the same origins as the main app plus any localhost port an AI harness
# might call from — the binding is 127.0.0.1-only so there's no remote risk.
agent_app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # 127.0.0.1 only → safe to wildcard origins here
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Auth dependency
# ---------------------------------------------------------------------------

def _check_token(x_agent_token: str | None) -> None:
    """Enforce the shared-secret header when AI_AGENT_SECRET is configured."""
    secret = getattr(settings, "ai_agent_secret", "")
    if not secret:
        return  # auth disabled
    if not x_agent_token or not secrets.compare_digest(x_agent_token, secret):
        raise HTTPException(status_code=401, detail="Invalid or missing X-Agent-Token.")


# ---------------------------------------------------------------------------
# Rate limiter (very light — 60 req/min per IP by default)
# ---------------------------------------------------------------------------

_agent_hits: dict[str, list[float]] = {}
_WINDOW = 60.0


def _rate_check(ip: str, limit: int = 60) -> None:
    now = time.monotonic()
    hits = _agent_hits.setdefault(ip, [])
    _agent_hits[ip] = [t for t in hits if now - t < _WINDOW]
    if len(_agent_hits[ip]) >= limit:
        raise HTTPException(status_code=429, detail="Agent rate limit exceeded. Slow down.")
    _agent_hits[ip].append(now)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_read(j: Job) -> JobRead:
    return JobRead(**{f: getattr(j, f) for f in JobRead.model_fields})


def _job_dict(j: Job) -> dict[str, Any]:
    return _to_read(j).model_dump()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@agent_app.get("/health", tags=["agent"])
def agent_health(x_agent_token: str | None = Header(default=None)) -> dict[str, Any]:
    """Readiness probe for the AI harness."""
    _check_token(x_agent_token)
    jobs = manager.list_jobs()
    return {
        "ok": True,
        "service": "GrabTube Agent API",
        "version": "1.0.0",
        "total_jobs": len(jobs),
        "active_jobs": sum(
            1 for j in jobs if j.status in ("downloading", "merging", "transcoding")
        ),
    }


@agent_app.post("/download", response_model=AgentJobResponse, tags=["agent"])
async def agent_download(
    body: AgentDownloadRequest,
    request: Request,
    x_agent_token: str | None = Header(default=None),
) -> AgentJobResponse:
    """
    Submit a URL for download, exactly as if the user pasted it into the GUI.

    The endpoint:
    1. Validates the URL (SSRF guard — only public http/https hosts).
    2. Optionally probes with yt-dlp to resolve title/thumbnail/duration.
    3. Creates a Job row and enqueues it in the download manager.
    4. Returns immediately with job_id; progress is tracked via
       GET /agent/status/{job_id} or the WebSocket at /ws/jobs.
    """
    ip = request.client.host if request.client else "127.0.0.1"
    _rate_check(ip)
    _check_token(x_agent_token)

    # -- 1. SSRF guard ---------------------------------------------------------
    try:
        await asyncio.to_thread(validate_public_url, body.url)
    except ValueError as exc:
        log.warning("agent_download: rejected URL %s — %s", body.url, exc)
        return AgentJobResponse(
            status="error",
            message=f"URL rejected: {exc}",
            url=body.url,
        )

    # -- 2. Normalise kind / quality ------------------------------------------
    kind = body.kind if body.kind in ("video", "audio") else "video"
    quality = body.quality or "1080p"
    audio_bitrate = body.audio_bitrate or "192"

    # -- 3. Validate clip (if supplied) ----------------------------------------
    try:
        cs, ce = validate_clip(body.clip_start, body.clip_end)
    except ValueError as exc:
        return AgentJobResponse(status="error", message=str(exc), url=body.url)

    # -- 4. Optional probe ------------------------------------------------------
    title = body.title or "Untitled"
    uploader = ""
    duration = body.duration or 0
    thumbnail = ""
    video_id = ""

    if body.probe:
        log.info("agent_download: probing %s", body.url)
        try:
            items, err = await asyncio.to_thread(probe_url, body.url)
        except Exception as exc:  # noqa: BLE001
            log.exception("agent_download: probe failed for %s", body.url)
            return AgentJobResponse(
                status="error",
                message=f"Probe failed: {exc}",
                url=body.url,
            )
        if err and not items:
            return AgentJobResponse(status="error", message=err, url=body.url)
        if items:
            first = items[0]
            title = first.get("title") or title
            uploader = first.get("uploader") or ""
            duration = first.get("duration") or duration
            thumbnail = first.get("thumbnail") or ""
            video_id = first.get("video_id") or ""

    # -- 5. Create the job record & enqueue ------------------------------------
    log.info("agent_download: enqueueing '%s' (%s)", title, body.url)
    with session() as s:
        job = Job(
            url=body.url,
            video_id=video_id,
            title=title,
            uploader=uploader,
            duration=duration,
            thumbnail=thumbnail,
            kind=kind,
            quality=quality,
            audio_bitrate=audio_bitrate,
            video_only=bool(body.video_only) and kind == "video",
            clip_start=cs,
            clip_end=ce,
        )
        s.add(job)
        s.commit()
        s.refresh(job)
        job_id = job.id

    manager.enqueue(job_id)

    log.info("agent_download: job %s queued for '%s'", job_id, title)
    return AgentJobResponse(
        status="queued",
        job_id=job_id,
        title=title,
        url=body.url,
        message="Download queued successfully.",
    )


@agent_app.get("/jobs", tags=["agent"])
def agent_list_jobs(
    x_agent_token: str | None = Header(default=None),
) -> list[dict[str, Any]]:
    """Return the full current job queue."""
    _check_token(x_agent_token)
    return [_job_dict(j) for j in manager.list_jobs()]


@agent_app.get("/status/{job_id}", tags=["agent"])
def agent_job_status(
    job_id: str,
    x_agent_token: str | None = Header(default=None),
) -> dict[str, Any]:
    """Return live status for a single job."""
    _check_token(x_agent_token)
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return _job_dict(job)


@agent_app.post("/cancel/{job_id}", tags=["agent"])
def agent_cancel_job(
    job_id: str,
    x_agent_token: str | None = Header(default=None),
) -> dict[str, Any]:
    """Cancel a running or queued job."""
    _check_token(x_agent_token)
    if not manager.get(job_id):
        raise HTTPException(status_code=404, detail="Job not found.")
    manager.cancel(job_id)
    return {"status": "cancelled", "job_id": job_id}

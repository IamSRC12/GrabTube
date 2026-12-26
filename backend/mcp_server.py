"""Standalone GrabTube MCP server (stdio, in-process — no HTTP server required)."""
from __future__ import annotations

import concurrent.futures
import logging
import os
import re
import shutil
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

# Ensure repo root is on sys.path regardless of the client's working directory.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Never log to stdout on a stdio MCP server (stdout carries JSON-RPC frames).
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("grabtube.mcp")

from mcp.server.mcpserver import MCPServer

from backend.app import storage
from backend.app.downloader import (
    COOKIE_FILE,
    DOWNLOAD_DIR,
    QUALITY_HEIGHTS,
    _base_opts,
    download_job_file,
    probe_url,
    validate_clip,
)
from backend.app.paths import long_path, safe_join, sanitize_filename, unique_path, validate_directory
from backend.app.security import friendly_error, validate_public_url

mcp = MCPServer("grabtube")

_MAX_BATCH = 25
_AUDIO_BITRATES = {"320", "256", "192", "128"}
_UNWANTED_REMIX_TERMS = (
    "amv",
    "edit",
    "slowed",
    "reverb",
    "nightcore",
    "sped up",
    "8d audio",
    "bass boosted",
)


def _default_output_dir() -> Path:
    configured = storage.get_download_dir()
    if configured:
        return Path(configured)
    profile = os.environ.get("USERPROFILE") or str(Path.home())
    return Path(profile) / "Videos" / "GrabTube"


def _resolve_output_dir(output_dir: str) -> tuple[bool, Path | None, str | None]:
    raw = (output_dir or "").strip().strip('"').strip("'")
    target = raw if raw else str(_default_output_dir())
    ok, resolved, err = validate_directory(target)
    if not ok:
        return False, None, err or "Invalid output directory."
    return True, Path(resolved), None


def _map_quality(kind: str, quality: str) -> tuple[str, str]:
    """Normalize (kind, quality) into (quality_label, audio_bitrate)."""
    q = (quality or "").strip()
    if kind == "audio":
        low = q.lower()
        if low == "m4a" or "passthrough" in low:
            return "M4A", "passthrough"
        m = re.search(r"\b(320|256|192|128)\b", q)
        if m:
            br = m.group(1)
            return f"MP3 {br}", br
        if not q:
            return "MP3 320", "320"
        raise ValueError("Audio quality must be one of: MP3 320, MP3 256, MP3 192, MP3 128, M4A.")

    if not q or q.lower() in ("best", "best available"):
        return "Best available", "192"
    normalized = q if q in QUALITY_HEIGHTS else (f"{q}p" if f"{q}p" in QUALITY_HEIGHTS else q)
    if normalized not in QUALITY_HEIGHTS:
        allowed = ", ".join(QUALITY_HEIGHTS.keys())
        raise ValueError(f"Video quality must be one of: {allowed}.")
    return normalized, "192"


def _move_to_output(src: Path, title: str, out_dir: Path, overwrite: bool) -> Path:
    safe_name = sanitize_filename(f"{(title or 'download').strip()}{src.suffix}", fallback=f"download{src.suffix}")
    target = safe_join(out_dir, safe_name)
    dest = target if overwrite else unique_path(target)
    if overwrite and dest.exists() and dest.resolve() != src.resolve():
        dest.unlink(missing_ok=True)
    shutil.move(str(long_path(src)), str(long_path(dest)))
    return dest


def _cleanup_temp(job_id: str) -> None:
    for p in DOWNLOAD_DIR.glob(f"{job_id}.*"):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _download_single_item(
    item: dict[str, Any],
    kind: Literal["video", "audio"],
    quality_label: str,
    audio_bitrate: str,
    out_dir: Path,
    clip_start: float | None,
    clip_end: float | None,
    overwrite: bool,
) -> dict[str, Any]:
    url = str(item["url"])
    title = str(item.get("title") or "Untitled")
    duration = int(item.get("duration") or 0)
    thumbnail = str(item.get("thumbnail") or "")
    cs, ce = validate_clip(clip_start, clip_end, duration)

    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    job_id = f"mcp_{uuid.uuid4().hex[:12]}"
    ready = threading.Event()
    ready.set()
    cancel_state = {"cancelled": False}

    try:
        res = download_job_file(
            job_id=job_id,
            url=url,
            kind=kind,
            quality=quality_label,
            audio_bitrate=audio_bitrate,
            progress_cb=lambda _p: None,
            pause_event=ready,
            cancel_state=cancel_state,
            clip_start=cs,
            clip_end=ce,
        )
        src = Path(res["filepath"])
        final_path = _move_to_output(src, title, out_dir, overwrite)
        return {
            "url": url,
            "title": title,
            "filepath": str(final_path),
            "filesize": final_path.stat().st_size,
            "duration": duration,
            "thumbnail": thumbnail,
        }
    finally:
        _cleanup_temp(job_id)


def _run_batch_download(
    urls: list[str],
    kind: Literal["video", "audio"],
    quality: str,
    output_dir: str,
    clip_start: float | None,
    clip_end: float | None,
    overwrite: bool,
    concurrency: int,
) -> dict[str, Any]:
    clean_urls = [u.strip() for u in urls if u and u.strip()]
    if not clean_urls:
        return {"ok": False, "error": "Provide at least one URL.", "downloaded": [], "failed": []}
    if len(clean_urls) > _MAX_BATCH:
        return {"ok": False, "error": f"Maximum {_MAX_BATCH} URLs per call.", "downloaded": [], "failed": []}

    try:
        quality_label, audio_bitrate = _map_quality(kind, quality)
        validate_clip(clip_start, clip_end)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "downloaded": [], "failed": []}

    ok_dir, out_dir, dir_err = _resolve_output_dir(output_dir)
    if not ok_dir or out_dir is None:
        return {"ok": False, "error": dir_err or "Invalid output directory.", "downloaded": [], "failed": []}

    workers = max(1, min(4, int(concurrency)))
    probe_items: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []

    for u in clean_urls:
        try:
            validate_public_url(u)
        except ValueError as exc:
            failed.append({"url": u, "error": str(exc)})
            continue
        items, err = probe_url(u)
        if err and not items:
            failed.append({"url": u, "error": err})
        else:
            probe_items.extend(items)

    downloaded: list[dict[str, Any]] = []
    if probe_items:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {
                pool.submit(
                    _download_single_item,
                    it,
                    kind,
                    quality_label,
                    audio_bitrate,
                    out_dir,
                    clip_start,
                    clip_end,
                    overwrite,
                ): it
                for it in probe_items
            }
            for fut, it in futs.items():
                try:
                    downloaded.append(fut.result())
                except Exception as exc:  # noqa: BLE001
                    failed.append({"url": str(it.get("url") or ""), "error": str(exc)})

    return {
        "ok": len(downloaded) > 0 and len(failed) == 0,
        "output_dir": str(out_dir),
        "downloaded": downloaded,
        "failed": failed,
    }


def _resolve_query_to_url(query: str, official_audio_only: bool) -> tuple[str | None, str, str | None]:
    """Resolve a plain-text query via yt-dlp ytsearch5; returns (url, title, error)."""
    import yt_dlp

    q_lower = query.lower()
    disallowed = [term for term in _UNWANTED_REMIX_TERMS if term not in q_lower] if official_audio_only else []

    opts = {**_base_opts(), "extract_flat": "in_playlist", "noplaylist": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            res = ydl.extract_info(f"ytsearch5:{query}", download=False) or {}
    except Exception as exc:  # noqa: BLE001
        return None, "", friendly_error(exc)

    entries = [e for e in (res.get("entries") or []) if isinstance(e, dict)]
    if not entries:
        return None, "", f"No YouTube results found for '{query}'."

    def _entry_url(e: dict[str, Any]) -> str:
        raw = str(e.get("webpage_url") or e.get("url") or "")
        if raw.startswith(("http://", "https://")):
            return raw
        vid = str(e.get("id") or raw)
        return f"https://www.youtube.com/watch?v={vid}" if vid else ""

    picked: dict[str, Any] | None = None
    for entry in entries:
        title_l = str(entry.get("title") or "").lower()
        if any(re.search(rf"\b{re.escape(term)}\b", title_l) for term in disallowed):
            continue
        picked = entry
        break

    if picked is None:
        picked = entries[0]

    url = _entry_url(picked)
    if not url:
        return None, "", f"Could not resolve a playable URL for '{query}'."
    return url, str(picked.get("title") or ""), None


@mcp.tool()
def probe_media(urls: list[str]) -> dict[str, Any]:
    """Probe 1-25 media URLs or playlists and return metadata, heights, and estimated sizes."""
    clean_urls = list(dict.fromkeys(u.strip() for u in urls if u and u.strip()))
    if not clean_urls:
        return {"ok": False, "items": [], "errors": [{"url": "", "error": "Provide at least one URL."}]}
    if len(clean_urls) > _MAX_BATCH:
        return {"ok": False, "items": [], "errors": [{"url": "", "error": f"Maximum {_MAX_BATCH} URLs per call."}]}

    items: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for u in clean_urls:
        try:
            validate_public_url(u)
        except ValueError as exc:
            errors.append({"url": u, "error": str(exc)})
            continue
        found, err = probe_url(u)
        if err and not found:
            errors.append({"url": u, "error": err})
        for it in found:
            items.append(
                {
                    "video_id": it.get("video_id", ""),
                    "url": it.get("url", u),
                    "title": it.get("title", ""),
                    "uploader": it.get("uploader", ""),
                    "duration": it.get("duration", 0),
                    "available_heights": it.get("heights", []),
                    "thumbnail": it.get("thumbnail", ""),
                    "playlist_title": it.get("playlist_title", ""),
                    "playlist_index": it.get("playlist_index", 0),
                    "estimated_sizes": it.get("estimated_sizes", {}),
                }
            )

    return {"ok": len(items) > 0 and len(errors) == 0, "items": items, "errors": errors}


@mcp.tool()
def download_media(
    urls: list[str],
    kind: Literal["video", "audio"] = "audio",
    quality: str = "MP3 320",
    output_dir: str = "",
    clip_start: float | None = None,
    clip_end: float | None = None,
    overwrite: bool = False,
    concurrency: int = 3,
) -> dict[str, Any]:
    """Download 1-25 URLs/playlists directly in-process and save them into output_dir."""
    return _run_batch_download(
        urls=urls,
        kind=kind,
        quality=quality,
        output_dir=output_dir,
        clip_start=clip_start,
        clip_end=clip_end,
        overwrite=overwrite,
        concurrency=concurrency,
    )


@mcp.tool()
def search_and_download(
    queries: list[str],
    kind: Literal["video", "audio"] = "audio",
    quality: str = "MP3 320",
    output_dir: str = "",
    official_audio_only: bool = True,
    concurrency: int = 3,
) -> dict[str, Any]:
    """Resolve plain-text search queries (or URLs) on YouTube and download the top matches in parallel."""
    clean_queries = [q.strip() for q in queries if q and q.strip()]
    if not clean_queries:
        return {"ok": False, "error": "Provide at least one query or URL.", "resolved": [], "downloaded": [], "failed": []}
    if len(clean_queries) > _MAX_BATCH:
        return {"ok": False, "error": f"Maximum {_MAX_BATCH} queries per call.", "resolved": [], "downloaded": [], "failed": []}

    resolved: list[dict[str, str]] = []
    urls_to_download: list[str] = []
    pre_failed: list[dict[str, str]] = []

    for q in clean_queries:
        if q.startswith(("http://", "https://")):
            resolved.append({"query": q, "url": q, "title": ""})
            urls_to_download.append(q)
            continue
        url, title, err = _resolve_query_to_url(q, official_audio_only)
        if err or not url:
            pre_failed.append({"url": q, "error": err or "Search failed."})
        else:
            resolved.append({"query": q, "url": url, "title": title})
            urls_to_download.append(url)

    if not urls_to_download:
        return {
            "ok": False,
            "output_dir": str(_resolve_output_dir(output_dir)[1] or ""),
            "resolved": resolved,
            "downloaded": [],
            "failed": pre_failed,
        }

    result = _run_batch_download(
        urls=urls_to_download,
        kind=kind,
        quality=quality,
        output_dir=output_dir,
        clip_start=None,
        clip_end=None,
        overwrite=False,
        concurrency=concurrency,
    )
    all_failed = pre_failed + result.get("failed", [])
    result["failed"] = all_failed
    result["ok"] = len(result.get("downloaded", [])) > 0 and len(all_failed) == 0
    result["resolved"] = resolved
    return result


@mcp.tool()
def get_grabtube_status() -> dict[str, Any]:
    """Return ffmpeg, aria2c, cookies.txt availability, and the default download directory."""
    ffmpeg_path = shutil.which("ffmpeg")
    aria2c_path = shutil.which("aria2c")
    cookies_present = False
    cookies_size = 0
    try:
        cookies_size = COOKIE_FILE.stat().st_size
        cookies_present = cookies_size > 0
    except OSError:
        pass

    return {
        "ok": True,
        "ffmpeg": {"available": bool(ffmpeg_path), "path": ffmpeg_path or ""},
        "aria2c": {"available": bool(aria2c_path), "path": aria2c_path or ""},
        "cookies": {"present": cookies_present, "size": cookies_size, "path": str(COOKIE_FILE)},
        "default_download_dir": str(_default_output_dir()),
        "cache_dir": str(DOWNLOAD_DIR),
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

"""yt-dlp extraction engine: probing, format selection, downloading.

Speed notes:
- concurrent_fragment_downloads=4 for parallel HLS/DASH fragments.
- aria2c is used as external downloader when present on the host.
- No re-encode when the container already matches (MP4 merge / M4A passthrough).
- Probe results cached in Redis for 10 min keyed by video ID (in-memory fallback).
- Binaries are only ever invoked by yt-dlp with argument arrays; user strings
  never touch a shell.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .appdirs import CACHE_DIR, DATA_DIR
from .config import settings

DOWNLOAD_DIR = CACHE_DIR
COOKIE_FILE = DATA_DIR / "cookies.txt"

QUALITY_HEIGHTS: dict[str, int | None] = {
    "Best available": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}

AUDIO_LABELS = ("MP3 320", "MP3 256", "MP3 192", "MP3 128", "M4A")


def build_format_selector(quality: str, kind: str, audio_bitrate: str = "192", video_only: bool = False) -> str:
    """Map a UI quality choice to a yt-dlp format selector with fallback."""
    if kind == "audio":
        if audio_bitrate == "passthrough":
            return "ba[ext=m4a]/ba/b"  # fastest path: no re-encode
        return "ba/b"
    if video_only:
        # mute: video-only DASH streams (acodec=none), prefer mp4 container
        v = "bv*" if quality == "Best available" or quality not in QUALITY_HEIGHTS or QUALITY_HEIGHTS[quality] is None else f"bv*[height<={QUALITY_HEIGHTS[quality]}]"
        return f"{v}[acodec=none][ext=mp4]/{v}[acodec=none]"
    height = QUALITY_HEIGHTS.get(quality)
    if height is None:
        return "bv*+ba/b"
    return f"bv*[height<={height}]+ba/b[height<={height}]"


def postprocessors_for(kind: str, audio_bitrate: str = "192") -> list[dict[str, Any]]:
    if kind == "audio":
        if audio_bitrate == "passthrough":
            return []  # M4A passthrough: skip transcoding entirely
        return [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(audio_bitrate)}]
    return []  # video merges to MP4 without re-encoding the streams


def available_heights(info: dict[str, Any]) -> list[int]:
    heights = set()
    for f in info.get("formats") or []:
        h = f.get("height")
        if h and (f.get("vcodec") or "none") != "none":
            heights.add(int(h))
    return sorted(heights)


def estimate_sizes(info: dict[str, Any], duration: int) -> dict[str, int | None]:
    """Estimated output bytes per quality label (None = unknown -> show ~)."""
    out: dict[str, int | None] = {}
    fmts = info.get("formats") or []
    dur = duration or int(info.get("duration") or 0) or 0
    for label, h in QUALITY_HEIGHTS.items():
        if h is None:
            cands = [f for f in fmts if (f.get("vcodec") or "none") != "none"]
        else:
            cands = [f for f in fmts if (f.get("height") or 0) and int(f.get("height")) <= h and (f.get("vcodec") or "none") != "none"]
        if not cands:
            out[label] = None
            continue
        best = max(cands, key=lambda f: (int(f.get("height") or 0), int(f.get("tbr") or 0)))
        size = best.get("filesize") or best.get("filesize_approx")
        if size:
            out[label] = int(size) + _audio_bytes(fmts, dur)
        elif best.get("tbr") and dur:
            out[label] = int(float(best["tbr"]) * 1000 / 8 * dur) + _audio_bytes(fmts, dur)
        else:
            out[label] = None
    for kbps in ("320", "256", "192", "128"):
        out[f"MP3 {kbps}"] = int(kbps) * 1000 // 8 * dur if dur else None
    if dur:
        a = next((f for f in fmts if (f.get("acodec") or "none") != "none" and f.get("filesize")), None)
        out["M4A"] = int(a["filesize"]) if a else None
    else:
        out["M4A"] = None
    return out


def _audio_bytes(fmts: list[dict[str, Any]], dur: int) -> int:
    a = next((f for f in fmts if (f.get("vcodec") or "none") == "none" and (f.get("acodec") or "none") != "none"), None)
    if not a:
        return 0
    if a.get("filesize"):
        return int(a["filesize"])
    if a.get("tbr") and dur:
        return int(float(a["tbr"]) * 1000 / 8 * dur)
    return 0


# ---- probe cache (Redis, in-memory fallback) ----
_mem_cache: dict[str, tuple[float, Any]] = {}
_redis = None
try:
    import redis as _redis_lib

    try:
        _redis = _redis_lib.Redis.from_url(settings.redis_url, socket_timeout=2)
        _redis.ping()
    except Exception:
        _redis = None
except ImportError:
    _redis = None


def _cache_get(key: str) -> Any | None:
    import json as _json

    if _redis is not None:
        try:
            raw = _redis.get(key)
            return _json.loads(raw) if raw else None
        except Exception:
            pass
    hit = _mem_cache.get(key)
    if hit and time.time() - hit[0] < settings.probe_cache_ttl:
        return hit[1]
    return None


def _cache_set(key: str, value: Any) -> None:
    import json as _json

    try:
        payload = _json.dumps(value, default=str)
    except Exception:
        return
    if _redis is not None:
        try:
            _redis.setex(key, settings.probe_cache_ttl, payload)
            return
        except Exception:
            pass
    _mem_cache[key] = (time.time(), value)


def _base_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": False,
        "socket_timeout": 15,
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 4,
    }
    if shutil.which("aria2c"):  # external downloader when present on host
        opts["external_downloader"] = "aria2c"
        opts["external_downloader_args"] = ["-x", "4", "-s", "4", "-k", "1M"]
    try:
        if COOKIE_FILE.stat().st_size > 0:  # members-only / private access
            opts["cookiefile"] = str(COOKIE_FILE)
    except OSError:
        pass
    return opts


def validate_clip(clip_start: float | None, clip_end: float | None, duration: int = 0) -> tuple[float | None, float | None]:
    """Normalize/validate a trim request; raises ValueError with a user-facing message."""
    s = None if clip_start is None else float(clip_start)
    e = None if clip_end is None else float(clip_end)
    if s is not None and s < 0:
        raise ValueError("Clip start can't be negative.")
    if e is not None and e <= 0:
        raise ValueError("Clip end must be after the start.")
    if s is not None and e is not None and e <= s:
        raise ValueError("Clip end must be after the start.")
    if duration and s is not None and s >= duration:
        raise ValueError("Clip start is past the end of the track.")
    if duration and e is not None and e > duration:
        e = float(duration)  # clamp to what exists
    if s is None and e is None:
        return None, None
    return (s or 0.0), e


def download_opts_for(
    kind: str,
    quality: str,
    audio_bitrate: str,
    job_id: str,
    clip_start: float | None = None,
    clip_end: float | None = None,
    video_only: bool = False,
) -> dict[str, Any]:
    """yt-dlp options for one job: format map + optional section trim."""
    fmt = build_format_selector(quality, kind, audio_bitrate, video_only)
    opts: dict[str, Any] = _base_opts()
    opts.update(
        {
            "format": fmt,
            "outtmpl": str(DOWNLOAD_DIR / f"{job_id}.%(ext)s"),
            "postprocessors": postprocessors_for(kind, audio_bitrate),
            "noprogress": False,
        }
    )
    if kind == "video":
        opts["merge_output_format"] = "mp4"  # mux only, no stream re-encode
    elif audio_bitrate == "passthrough":
        opts["merge_output_format"] = "m4a"
    if clip_start or clip_end:
        from yt_dlp.utils import download_range_func

        # server-side section download: only the requested part is fetched,
        # then the normal merge/transcode pipeline runs on it
        opts["download_ranges"] = download_range_func(None, [((clip_start or 0.0), (clip_end if clip_end else float("inf")))])
        opts["force_keyframes_at_cuts"] = True
    return opts


def _thumb(info: dict[str, Any]) -> str:
    if info.get("thumbnail"):
        return str(info["thumbnail"])
    thumbs = info.get("thumbnails") or []
    return str(thumbs[-1].get("url", "")) if thumbs else ""


def _full_info(url: str) -> dict[str, Any]:
    import yt_dlp

    opts = _base_opts()
    with yt_dlp.YoutubeDL(opts) as ydl:
        return dict(ydl.extract_info(url, download=False) or {})


def _item_from_info(info: dict[str, Any], url: str, playlist_title: str = "", index: int = 0) -> dict[str, Any]:
    vid = str(info.get("id") or "")
    key = f"probevid:{vid}" if vid else f"probeurl:{hashlib.sha1(url.encode()).hexdigest()}"
    cached = _cache_get(key) if vid else None
    if cached:
        cached = dict(cached)
        cached.update({"url": url, "playlist_title": playlist_title, "playlist_index": index})
        return cached
    duration = int(info.get("duration") or 0)
    item = {
        "video_id": vid,
        "url": info.get("webpage_url") or url,
        "title": str(info.get("title") or "Untitled"),
        "uploader": str(info.get("uploader") or info.get("channel") or ""),
        "duration": duration,
        "thumbnail": _thumb(info),
        "heights": available_heights(info),
        "playlist_title": playlist_title,
        "playlist_index": index,
        "estimated_sizes": estimate_sizes(info, duration),
    }
    if vid:
        _cache_set(key, item)
    return item


def probe_url(url: str) -> tuple[list[dict[str, Any]], str | None]:
    """Flat playlist detection, then full per-video extraction (cached)."""
    import yt_dlp

    key = f"probeurl:{hashlib.sha1(url.encode()).hexdigest()}"
    cached = _cache_get(key)
    if cached:
        return list(cached), None
    try:
        flat_opts = {**_base_opts(), "extract_flat": "in_playlist"}
        with yt_dlp.YoutubeDL(flat_opts) as ydl:
            flat = ydl.extract_info(url, download=False) or {}
        if flat.get("_type") == "playlist":
            title = str(flat.get("title") or "Playlist")
            entries = [e for e in (flat.get("entries") or []) if e][: settings.max_urls_per_batch]
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futs = {pool.submit(_safe_full, (e.get("url") or e.get("webpage_url") or url)): i for i, e in enumerate(entries)}
                indexed: dict[int, dict[str, Any]] = {}
                for fut, i in futs.items():
                    info = fut.result()
                    if info:
                        indexed[i] = _item_from_info(info, info.get("webpage_url") or url, title, i + 1)
            items = [indexed[i] for i in sorted(indexed)]
            err = None if items else "No downloadable entries found in this playlist."
            if items:
                _cache_set(key, items)
            return items, err
        info = _full_info(url)
        item = _item_from_info(info, url)
        _cache_set(key, [item])
        return [item], None
    except Exception as exc:  # mapped at the boundary, never raw
        from .security import friendly_error

        return [], friendly_error(exc)


def _safe_full(url: str) -> dict[str, Any] | None:
    try:
        return _full_info(url)
    except Exception:
        return None


class CancelledError(RuntimeError):
    pass


_JUNK_SUFFIXES = {".part", ".ytdl", ".temp", ".tmp"}


def _pick_output(job_id: str) -> Path | None:
    cands = [
        p for p in DOWNLOAD_DIR.glob(f"{job_id}.*")
        if p.is_file() and p.suffix.lower() not in _JUNK_SUFFIXES and ".f" not in p.stem[len(job_id):]
    ]
    return max(cands, key=lambda p: p.stat().st_size) if cands else None


def download_job_file(
    job_id: str,
    url: str,
    kind: str,
    quality: str,
    audio_bitrate: str,
    progress_cb: Callable[[dict[str, Any]], None],
    pause_event: threading.Event,
    cancel_state: dict[str, bool],
    max_attempts: int = 3,
    clip_start: float | None = None,
    clip_end: float | None = None,
    video_only: bool = False,
) -> dict[str, Any]:
    """Download + merge/transcode. Reports ONE overall percent across video+audio
    streams, numeric speed (bytes/s) and eta (seconds). Retries transient errors."""
    import yt_dlp

    from .security import friendly_error, is_transient

    opts = download_opts_for(kind, quality, audio_bitrate, job_id, clip_start, clip_end, video_only)
    state = {"done_streams": 0}

    def wait_if_paused() -> None:
        while not pause_event.is_set():
            if cancel_state.get("cancelled"):
                raise CancelledError("cancelled by user")
            time.sleep(0.2)
        if cancel_state.get("cancelled"):
            raise CancelledError("cancelled by user")

    def hook(d: dict[str, Any]) -> None:
        wait_if_paused()
        info = d.get("info_dict") or {}
        n_streams = max(1, len(info.get("requested_formats") or []))
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            pct: float | None = (done / total * 100.0) if total else None
            if pct is None and d.get("fragment_index") and d.get("fragment_count"):
                pct = d["fragment_index"] / d["fragment_count"] * 100.0
            overall = None
            if pct is not None:
                idx = min(state["done_streams"], n_streams - 1)
                overall = round((idx * 100.0 + min(pct, 100.0)) / n_streams, 1)
            progress_cb({
                "stage": "downloading",
                "percent": overall,
                "speed": d.get("speed"),
                "eta": d.get("eta"),
                "downloaded_bytes": done or None,
                "total_bytes": total or None,
            })
        elif status == "finished":
            state["done_streams"] += 1
            if state["done_streams"] >= n_streams:
                stage = "transcoding" if kind == "audio" and audio_bitrate != "passthrough" else "merging"
                progress_cb({"stage": stage, "percent": 100.0})

    def pp_hook(d: dict[str, Any]) -> None:
        if d.get("status") != "started":
            return
        name = str(d.get("postprocessor") or "")
        if name in ("Merger", "FFmpegMerger"):
            progress_cb({"stage": "merging", "percent": 100.0})
        elif name in ("ExtractAudio", "FFmpegExtractAudio"):
            progress_cb({"stage": "transcoding", "percent": 100.0})

    opts["progress_hooks"] = [hook]
    opts["postprocessor_hooks"] = [pp_hook]

    last_err: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        state["done_streams"] = 0
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            target = _pick_output(job_id)
            if not target:
                raise RuntimeError("Download finished but no file was produced.")
            return {"filepath": str(target), "filesize": target.stat().st_size}
        except CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            if cancel_state.get("cancelled"):
                raise CancelledError("cancelled by user")
            last_err = exc
            msg = friendly_error(exc)
            if attempt < max_attempts and is_transient(msg + " " + str(exc)):
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(msg) from exc
    raise RuntimeError(friendly_error(last_err) if last_err else "Download failed.")

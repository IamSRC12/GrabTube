"""Security helpers: filenames, signed tokens, SSRF guard, rate limiting."""
import collections
import ipaddress
import re
import socket
import time
from urllib.parse import urlparse

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import settings

_serializer = URLSafeTimedSerializer(settings.secret_key)

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WS = re.compile(r"\s+")


def sanitize_filename(name: str, limit: int = 120) -> str:
    """Turn a video title into a safe download filename (no ext)."""
    base = _WS.sub(" ", _ILLEGAL.sub("", (name or "").strip())).strip(" .")
    if not base:
        return "video"
    if len(base) > limit:
        base = base[:limit].rstrip(" .")
    return base or "video"


def sign_job(job_id: str) -> str:
    return _serializer.dumps({"jid": job_id})


def verify_job_token(token: str) -> str | None:
    try:
        data = _serializer.loads(token, max_age=settings.token_ttl_seconds)
        jid = data.get("jid")
        return jid if isinstance(jid, str) and jid else None
    except (BadSignature, SignatureExpired, Exception):
        return None


def validate_public_url(url: str) -> str:
    """Accept only http(s) URLs resolving to public hosts (SSRF guard)."""
    try:
        parts = urlparse(url)
    except Exception:
        raise ValueError("Malformed URL.")
    if parts.scheme not in ("http", "https"):
        raise ValueError("Only HTTP(S) URLs are allowed.")
    host = parts.hostname or ""
    if not host:
        raise ValueError("URL has no host.")
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        raise ValueError("Host could not be resolved.")
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise ValueError("URL resolves to a non-public host.")
    return url


class RateLimiter:
    """In-memory per-IP sliding-window limiter (single-host scope)."""

    def __init__(self, per_minute: int, window: float = 60.0) -> None:
        self.per_minute = per_minute
        self.window = window
        self.hits: dict[str, collections.deque[float]] = collections.defaultdict(collections.deque)

    def check(self, ip: str) -> bool:
        now = time.monotonic()
        dq = self.hits[ip]
        while dq and now - dq[0] > self.window:
            dq.popleft()
        if len(dq) >= self.per_minute:
            return False
        dq.append(now)
        return True


def friendly_error(exc: Exception) -> str:
    """Map yt-dlp/network errors to clear user-facing messages."""
    msg = str(exc) if str(exc) else type(exc).__name__
    low = msg.lower()
    if "private" in low:
        return "This video is private."
    if "not available" in low or "unavailable" in low or "removed" in low or "deleted" in low:
        return "This video is unavailable or was removed."
    if "region" in low or "geo" in low or "blocked" in low:
        return "This video is region-blocked."
    if re.search(r"\bage[- ]?(restrict|gate|verif)|confirm your age", low):
        return "Age-restricted video — add cookies in Settings, then retry."
    if re.search(r"sign in|log in|login required|requires? authentication|cookies?", low):
        return "This post needs a sign-in — add cookies in Settings, then retry."
    if "live" in low and ("not yet" in low or "hasn't ended" in low or "has not ended" in low or "upcoming" in low):
        return "Live stream has not ended yet."
    if "timed out" in low or "timeout" in low or "connection" in low or "network" in low or "temporarily" in low:
        return "Network timeout — please retry."
    if "unsupported url" in low or "no video" in low:
        return "Unsupported URL — no video found."
    # Never leak tracebacks; keep one short line.
    short = msg.strip().splitlines()[0] if msg.strip() else "Download failed."
    return short[:200]


def is_transient(message: str) -> bool:
    low = message.lower()
    return any(k in low for k in ("timed out", "timeout", "connection", "network", "temporarily", "reset", " 429", " 503", " 502", " 500"))

"""Pull supported video links out of messy text: regex pass + optional Groq pass.

Supported platforms (all handled natively by yt-dlp):
YouTube, Facebook, Instagram, Twitter/X.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

log = logging.getLogger("grabtube.extract")

# host suffix -> platform. Sub-domains (m., mobile., web., www.) are matched too.
_HOSTS: dict[str, str] = {
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "youtube-nocookie.com": "youtube",
    "facebook.com": "facebook",
    "fb.watch": "facebook",
    "fb.com": "facebook",
    "instagram.com": "instagram",
    "instagr.am": "instagram",
    "twitter.com": "twitter",
    "x.com": "twitter",
}

# Any http(s) URL (scheme optional) that has a host + path. Host allowlist is
# applied afterwards, so unrelated links are ignored.
_URL_RE = re.compile(
    r"(?<![\w.-])(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}/[^\s<>\"'`\[\]{}|\\^]+",
    re.I,
)
_DROP = {"si", "feature", "pp", "ab_channel", "app"}
_TRACKING = {
    "fbclid", "gclid", "igshid", "igsh", "mibextid", "ref", "ref_src", "ref_url",
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "s", "t",
}
_MAX_AI_CHARS = 24_000


def _platform(host: str) -> str | None:
    host = host.lower().strip(".")
    for suffix, platform in _HOSTS.items():
        if host == suffix or host.endswith("." + suffix):
            return platform
    return None


def clean_url(raw: str) -> str | None:
    u = (raw or "").strip().strip("<>\"'`").rstrip(".,;:!?)")
    if not u:
        return None
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u.lstrip("/")
    try:
        p = urlparse(u)
    except ValueError:
        return None
    if not _platform(p.hostname or ""):
        return None
    if p.path in ("", "/") and not re.search(r"[?&]v=", p.query):
        return None
    dropped = _DROP if _platform(p.hostname or "") == "youtube" else set()
    query = urlencode(
        [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k not in dropped and k not in _TRACKING]
    )
    return urlunparse(("https", p.netloc, p.path, "", query, ""))


def _key(u: str) -> str:
    """Stable identity for de-duplication, ignoring tracking params."""
    p = urlparse(u)
    host = re.sub(r"^(www|m|mobile|web)\.", "", (p.hostname or "").lower())
    platform = _platform(host) or host
    path = p.path.rstrip("/")
    q = dict(parse_qsl(p.query))

    if platform == "youtube":
        vid = path.strip("/") if host == "youtu.be" else q.get("v", "")
        if vid:
            return f"yt:{vid}|{q.get('list', '')}"
    elif platform == "twitter":
        m = re.search(r"/status(?:es)?/(\d+)", path)
        if m:
            return f"tw:{m.group(1)}"
    elif platform == "instagram":
        m = re.search(r"/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", path)
        if m:
            return f"ig:{m.group(1)}"
    elif platform == "facebook":
        if host == "fb.watch":
            return f"fb:{path.lstrip('/')}"
        m = re.search(r"/(?:videos|reel|watch)/(?:[^/]+/)?(\d+)", path)
        if m:
            return f"fb:{m.group(1)}"
        if q.get("v"):
            return f"fb:{q['v']}"
    return f"{platform}{path}?{urlencode(sorted(q.items()))}"


def _ident(u: str) -> str:
    """Short id used to verify AI output really came from the input text."""
    p = urlparse(u)
    q = dict(parse_qsl(p.query))
    m = re.search(r"/status(?:es)?/(\d+)", p.path)
    if m:
        return m.group(1)
    return q.get("v") or q.get("list") or p.path.rstrip("/").split("/")[-1]


def dedupe(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        k = _key(u)
        if k not in seen:
            seen.add(k)
            out.append(u)
    return out


def regex_urls(text: str) -> list[str]:
    return dedupe([c for c in (clean_url(m) for m in _URL_RE.findall(text or "")) if c])


async def _ai_urls(text: str, api_key: str, model: str) -> list[str]:
    from groq import AsyncGroq

    client = AsyncGroq(api_key=api_key, timeout=15.0, max_retries=1)
    prompt = (
        "Find every video link in the text below from YouTube, Facebook, Instagram, "
        "Twitter or X, including links without https://, split across lines, or written "
        "like 'youtube dot com'. Rebuild each as a full https URL. "
        'Respond with JSON exactly like {"urls": ["https://..."]}. If none, respond {"urls": []}.\n\n'
        "TEXT:\n" + text[:_MAX_AI_CHARS]
    )
    resp = await client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": "You extract URLs and reply with JSON only."},
            {"role": "user", "content": prompt},
        ],
    )
    data = json.loads(resp.choices[0].message.content or "{}")
    raw = data.get("urls", []) if isinstance(data, dict) else data
    return [str(u) for u in raw] if isinstance(raw, list) else []


async def extract_supported_urls(text: str, api_key: str, model: str) -> tuple[list[str], str]:
    found = regex_urls(text)
    if not api_key:
        return found, "regex"
    try:
        ai = await asyncio.wait_for(_ai_urls(text, api_key, model), timeout=20)
    except Exception as exc:  # noqa: BLE001 - AI is best-effort
        log.warning("AI extraction failed, using regex only: %s", exc)
        return found, "regex"
    # Anti-hallucination: the video/playlist id must literally appear in the input.
    extra = [c for c in (clean_url(u) for u in ai) if c and _ident(c) and _ident(c) in text]
    return dedupe(found + extra), "ai"


# Backwards-compatible alias (older call sites).
extract_youtube_urls = extract_supported_urls

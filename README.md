# GrabTube — fast video downloader (MP4 / MP3)

Download videos from **YouTube, Facebook, Instagram, Twitter/X** (plus anything
else yt-dlp supports) by pasting links straight into the box — no extra steps.

Dark-red + gold UI, FastAPI + yt-dlp backend, React 18 + TS frontend.


## Screenshots

![GrabTube Downloader UI](assets/preview.png)

| Audio Mode (MP3 / Clip) | Settings & Cookies Panel |
| :---: | :---: |
| ![GrabTube Audio Mode](assets/preview-audio-mode.png) | ![GrabTube Settings](assets/preview-settings.png) |

## Prerequisites

- Python 3.12+ (via `uv` or system Python)
- Node.js 20+ (for the frontend)
- **ffmpeg** on PATH — required for merging/transcoding (`ffmpeg -version` to check;
  Windows: `winget install Gyan.FFmpeg`, macOS: `brew install ffmpeg`)
- **aria2c** optional — used automatically as external downloader when present
  (`winget install aria2.aria2`, `brew install aria2`)

## Local run (easiest)

Double-click **`start.bat`** (or `bash start.sh`): it creates `.env` if missing,
installs backend deps into `.venv`, builds the frontend, then serves **API + UI
on http://localhost:8000** and opens your browser.

Manual equivalent:

```bat
uv venv --python 3.12
.venv\Scripts\python -m pip install -r backend\requirements.txt
cd frontend && npm install && npm run build && cd ..
.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Frontend dev mode (hot reload, proxies /api + /ws to :8000):

```bat
cd frontend && npm install && npm run dev
```

## Docker deploy

```bash
cp .env.example .env   # set SECRET_KEY!
docker compose up --build
```

Services: `api` (:8000), `worker` (2h file-purge loop), `redis` (10-min probe
cache), `frontend` (:8080, nginx serves the built UI and proxies /api + /ws).
Prefer Caddy? See `Caddyfile`.


## Optional: Groq API Key (AI Link Extraction)

GrabTube includes an **AI extract** box (`POST /api/extract-urls`) that pulls clean video URLs out of messy text (emails, chats, docs). To enable LLM-powered extraction, add your Groq API key to `.env`:

```env
GROQ_API_KEY=gsk_your_key_here
GROQ_MODEL=llama-3.1-8b-instant
```

- Get a key from the [Groq Console](https://console.groq.com/keys).
- **Optional:** Core downloading works without a Groq key; leaving `GROQ_API_KEY` empty disables only the AI-powered extraction step.
- Never commit your `.env` file (it is already listed in `.gitignore`).

## API

| Method | Route | Notes |
|---|---|---|
| POST | /api/probe | `{urls[]}` → metadata + format matrix + sizes |
| POST | /api/extract-urls | pull supported links out of pasted text |
| POST | /api/jobs | enqueue batch |
| GET/… | /api/jobs… | list, get, pause/resume/cancel/retry, control |
| WS | /ws/jobs | `{job_id,status,percent,speed,eta,stage}` (SSE fallback: /api/events) |
| GET | /api/download/{id}?token= | signed, expiring file link |
| POST | /api/zip | stream 2+ finished files as ZIP (chunked, not buffered) |
| GET/POST/DELETE | /api/cookies | paste cookies.txt to unlock members-only / private / age-gated |

## Supported sites

Paste any link into the **Links** box — YouTube, Facebook, Instagram and
Twitter/X are recognised automatically (scheme-less links and tracking params
like `?igsh=` / `?s=` are cleaned up). YouTube playlists still expand into
per-video cards. Facebook videos, Instagram reels/posts and X/Twitter videos
work the same way; Instagram and private/X-rated posts usually need cookies.

## Members-only, private & age-gated

Open Settings (gear icon) → paste a cookies.txt export captured while logged
into the site (YouTube, Facebook, Instagram or X). yt-dlp then uses it for
probing and downloading, so membership videos, private posts and age-gated
content work. Remove it anytime from the same panel.

## Playlists & download-all

Playlist/channel URLs expand to checkbox cards grouped under a
**“Playlist download (N)”** one-click button. Each card has a **Preview**
button (embedded player) so you can watch/listen before downloading.
Finished files can be grabbed via per-row Save or **Download all**.
When Audio is picked, an optional **Clip start/end** (m:ss) downloads only
that section — verified sample-accurate (10s request → 10.00s MP3).

## Tests

```bat
.venv\Scripts\python -m pytest backend\tests -q
cd frontend && npm run test
```

## Layout

```
backend/app/{main,queue,downloader,security,models,schemas,config,db,cleanup_worker}.py
frontend/src/{App,components,lib,state,hooks}
docker-compose.yml  Caddyfile  .env.example  start.bat
```

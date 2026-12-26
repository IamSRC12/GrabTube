# GrabTube Desktop Build

## Prerequisites

- Python 3.12+
- Node.js 20+ (for frontend build)
- ffmpeg on PATH (required for merging/transcoding)
- aria2c on PATH (optional, for faster downloads)
- WebView2 Runtime (built into Windows 10/11)

## Build Steps

```bash
# 1. Build frontend
cd frontend
npm install
npm run build
cd ..

# 2. Install Python dependencies
.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
.venv/Scripts/python.exe -m pip install pyinstaller pywebview

# 3. Build desktop executable
.venv/Scripts/python.exe -m PyInstaller --clean grabtube.spec
```

## Output

The executable will be at `dist/GrabTube.exe` (~150-200 MB).

## Runtime Requirements

- **ffmpeg**: Must be on system PATH for video/audio merging
  - Windows: `winget install Gyan.FFmpeg`
- **aria2c**: Optional, for parallel fragment downloads
  - Windows: `winget install aria2.aria2`
- **WebView2**: Built into Windows 10/11 (version 1709+)

## Distribution

Copy `dist/GrabTube.exe` to target machine. No installation required - runs as standalone executable.

## Notes

- First launch extracts bundle to `%TEMP%\_MEIxxxxx` (may take 5-10 seconds)
- Downloads stored in `backend/data/downloads` relative to exe
- Cookies/database in `backend/data/grabtube.db` relative to exe
- Settings persist in `backend/data/` folder next to exe
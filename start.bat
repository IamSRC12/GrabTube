@echo off
setlocal
cd /d "%~dp0"

echo === GrabTube launcher ===

if not exist ".env" (
  echo [*] Creating .env from .env.example
  copy /y ".env.example" ".env" >nul
)

where uv >nul 2>nul
if errorlevel 1 (
  echo [*] Installing uv...
  powershell -NoProfile -Command "irm https://astral.sh/uv/install.ps1 | iex"
  set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)

set "NEED_VENV=0"
if not exist ".venv\Scripts\python.exe" set "NEED_VENV=1"
if "%NEED_VENV%"=="0" (
  ".venv\Scripts\python.exe" --version >nul 2>nul
  if errorlevel 1 set "NEED_VENV=1"
)
if "%NEED_VENV%"=="1" (
  echo [*] Creating Python 3.12 venv...
  uv venv --clear --python 3.12
  if errorlevel 1 (
    echo [!] uv venv failed. Install Python 3.12+ and retry.
    pause
    exit /b 1
  )
)

echo [*] Installing backend deps...
uv pip install --python ".venv\Scripts\python.exe" -q -r backend\requirements.txt
if errorlevel 1 (
  echo [!] Backend install failed.
  pause
  exit /b 1
)

set "PATH=%PATH%;C:\Program Files\nodejs"
where node >nul 2>nul
if errorlevel 1 (
  echo [!] Node.js not found - serving API only. Install Node 20+ for the full UI.
) else (
  echo [*] Building frontend...
  pushd frontend
  if not exist "node_modules\.bin\tsc.cmd" (
    echo [*] Installing frontend deps...
    call npm install
    if errorlevel 1 (
      popd
      echo [!] Frontend install failed.
      pause
      exit /b 1
    )
  )
  call npm run build
  if errorlevel 1 (
    popd
    echo [!] Frontend build failed.
    pause
    exit /b 1
  )
  popd
)

ffmpeg -version >nul 2>nul
if errorlevel 1 echo [!] ffmpeg not on PATH - downloads need it. winget install Gyan.FFmpeg
where aria2c >nul 2>nul
if errorlevel 1 echo [*] aria2c not found (optional speed boost). winget install aria2.aria2

echo [*] Starting GrabTube on http://localhost:5001 ...
start "" "http://localhost:5001"
".venv\Scripts\python.exe" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 5001

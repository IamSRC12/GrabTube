# -*- mode: python ; coding: utf-8 -*-

import os
import sys
from pathlib import Path

# PyInstaller executes spec in a context without __file__, use cwd
BASE_DIR = Path.cwd().absolute()
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

block_cipher = None

a = Analysis(
    ["desktop_entry.py"],
    pathex=[str(BASE_DIR), str(BACKEND_DIR)],
    binaries=[],
    datas=[
        (str(BACKEND_DIR / "app"), "backend/app"),
        (str(FRONTEND_DIST), "frontend/dist"),
    ],
    hiddenimports=[
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets.wsproto_impl",
        "uvicorn.lifespan.on",
        "sqlmodel",
        "pydantic_core",
        "yt_dlp",
        "yt_dlp.extractor.youtube",
        "yt_dlp.extractor.generic",
        "redis",
        "itsdangerous",
        "webview",
        "webview.platforms.edgechromium",
        "clr_loader",
        "pythonnet",
        "groq",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="GrabTube",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(BASE_DIR / "assets" / "icon.ico") if (BASE_DIR / "assets" / "icon.ico").exists() else None,
)
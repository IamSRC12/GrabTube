"""GrabTube desktop launcher using pywebview (WebView2 on Windows)."""
from __future__ import annotations

import logging
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

import webview
import uvicorn
from fastapi import FastAPI

from .main import app
from .agent import agent_app
from .config import settings
from . import storage
from .appdirs import DATA_DIR
log = logging.getLogger(__name__)

APP_VERSION = "1.1.0"


def default_download_dir() -> Path:
    """Prefer the real Videos/Downloads folder; avoid defaulting into OneDrive."""
    home = Path.home()
    for name in ("Videos", "Downloads", "Movies"):
        candidate = home / name
        if candidate.is_dir():
            return candidate / "GrabTube"
    return home / "GrabTube"


class DesktopAPI:
    """Exposed to JS as window.pywebview.api."""

    def __init__(self) -> None:
        self._window: Optional["webview.Window"] = None
        self._last_dir: Optional[str] = None

    def attach(self, window: "webview.Window") -> None:
        self._window = window

    # ---------- capability probe ----------

    def is_desktop(self) -> bool:
        return True

    def app_version(self) -> str:
        return APP_VERSION

    def get_default_download_dir(self) -> str:
        return str(default_download_dir())

    # ---------- folder picker ----------

    def pick_folder(self, initial: Optional[str] = None) -> Optional[str]:
        """Native folder dialog. Returns absolute path, or None if cancelled."""
        window = self._window or (webview.windows[0] if webview.windows else None)
        if window is None:
            log.error("pick_folder called before window was created")
            return None

        start = initial or self._last_dir or str(default_download_dir())
        try:
            start_path = Path(start).expanduser()
            if not start_path.is_dir():
                start_path = start_path.parent if start_path.parent.is_dir() else Path.home()
        except (OSError, ValueError):
            start_path = Path.home()

        try:
            dialog_type = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
            result = window.create_file_dialog(
                dialog_type,
                directory=str(start_path),
                allow_multiple=False,
            )
        except Exception:
            log.exception("native folder dialog failed")
            raise RuntimeError("The system folder dialog could not be opened.")

        if not result:
            return None  # user cancelled

        chosen = result[0] if isinstance(result, (list, tuple)) else str(result)
        chosen_path = Path(chosen).expanduser()

        # Verify writability now, so the user finds out here and not mid-download.
        try:
            chosen_path.mkdir(parents=True, exist_ok=True)
            probe = chosen_path / ".grabtube_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError as exc:
            raise RuntimeError(f"Cannot write to that folder: {exc.strerror or exc}")

        self._last_dir = str(chosen_path)
        return str(chosen_path)

    # ---------- shell integration ----------

    def open_path(self, path: str) -> bool:
        """Open a folder in the OS file manager."""
        target = Path(path).expanduser()
        if not target.exists():
            return False
        try:
            system = platform.system()
            if system == "Windows":
                os.startfile(str(target))  # noqa: S606 - user-initiated
            elif system == "Darwin":
                subprocess.run(["open", str(target)], check=False)
            else:
                subprocess.run(["xdg-open", str(target)], check=False)
            return True
        except OSError:
            log.exception("open_path failed for %s", target)
            return False

    def reveal_in_explorer(self, path: str) -> bool:
        """Open the file manager with the given file selected."""
        target = Path(path).expanduser()
        if not target.exists():
            return self.open_path(str(target.parent))
        try:
            system = platform.system()
            if system == "Windows":
                subprocess.run(["explorer", f"/select,{target}"], check=False)
            elif system == "Darwin":
                subprocess.run(["open", "-R", str(target)], check=False)
            else:
                return self.open_path(str(target.parent))
            return True
        except OSError:
            log.exception("reveal_in_explorer failed for %s", target)
            return False


def find_free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("", 0))
        return s.getsockname()[1]


def run_server(port: int, ready: threading.Event, error_holder: list) -> None:
    try:
        os.environ["GRABTUBE_DESKTOP"] = "1"
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        server = uvicorn.Server(config)
        ready.set()
        server.run()
    except Exception as e:
        error_holder.append(e)
        ready.set()


def run_agent_server(port: int) -> None:
    """Run the AI Agent API on a fixed, well-known port (AI_AGENT_PORT).

    This second uvicorn instance serves *only* the agent_app so the harness
    always knows the exact address (127.0.0.1:<AI_AGENT_PORT>) regardless of
    which ephemeral port the main GUI server picked.

    The function blocks until uvicorn exits and is meant to be called from a
    daemon thread — no ready-event needed because the harness should poll
    GET /agent/health until it gets a 200.
    """
    try:
        # agent_app is a standalone FastAPI app; it shares the same in-process
        # state (manager, session, etc.) because Python modules are singletons.
        # Mount it under /agent so the harness sees the documented
        # 127.0.0.1:<port>/agent/health path.
        agent_host = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        agent_host.mount("/agent", agent_app)
        config = uvicorn.Config(
            agent_host,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            lifespan="off",   # lifespan (DB init, cleanup loop) is owned by the main app
        )
        uvicorn.Server(config).run()
    except Exception:
        log.exception("Agent server crashed on port %d", port)


def wait_for_server(url: str, timeout: float = 15.0) -> bool:
    import urllib.request

    start = time.time()
    while time.time() - start < timeout:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


# Single-instance guard (prevents two EXEs fighting over the port)
_LOCK_HANDLE = None

def acquire_single_instance_lock() -> bool:
    global _LOCK_HANDLE
    lock_path = Path(tempfile.gettempdir()) / "grabtube.lock"
    try:
        if platform.system() == "Windows":
            import msvcrt
            _LOCK_HANDLE = open(lock_path, "a+b")
            msvcrt.locking(_LOCK_HANDLE.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            _LOCK_HANDLE = open(lock_path, "a+b")
            fcntl.flock(_LOCK_HANDLE, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def main() -> None:
    import tempfile
    
    if not acquire_single_instance_lock():
        print("Another instance is already running")
        sys.exit(1)

    if not storage.get_download_dir():
        try:
            storage.set_download_dir(str(default_download_dir()))  # finished files never sit in temp
        except ValueError:
            pass

    log_file = Path(os.environ.get("TEMP", ".")) / "grabtube_desktop.log"
    def log(msg: str) -> None:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
        print(msg, flush=True)

    log("=== GrabTube Desktop Starting ===")
    log(f"Python: {sys.executable}")
    log(f"Frozen: {getattr(sys, 'frozen', False)}")
    if getattr(sys, "frozen", False):
        log(f"MEIPASS: {getattr(sys, '_MEIPASS', 'N/A')}")
        # Debug: check frontend dist
        meipass = getattr(sys, '_MEIPASS', '')
        if meipass:
            dist_path = Path(meipass) / "frontend" / "dist"
            log(f"Frontend dist path: {dist_path}")
            log(f"Frontend dist exists: {dist_path.exists()}")
            if dist_path.exists():
                log(f"Frontend dist contents: {list(dist_path.iterdir())}")
                index_html = dist_path / "index.html"
                log(f"index.html exists: {index_html.exists()}")
                assets = dist_path / "assets"
                log(f"assets dir exists: {assets.exists()}")
                if assets.exists():
                    log(f"assets contents: {list(assets.iterdir())}")

    port = find_free_port()
    ready = threading.Event()
    errors = []

    server_thread = threading.Thread(target=run_server, args=(port, ready, errors), daemon=True)
    server_thread.start()

    # ── AI Agent listener (fixed port) ─────────────────────────────────────
    # Start only when AI_AGENT_PORT is non-zero (set to 0 in .env to disable).
    agent_port = getattr(settings, "ai_agent_port", 5001)
    if agent_port:
        agent_thread = threading.Thread(
            target=run_agent_server, args=(agent_port,), daemon=True, name="grabtube-agent"
        )
        agent_thread.start()
        log(f"AI Agent API starting on http://127.0.0.1:{agent_port}/agent/")
        log(f"  POST /agent/download   — queue a URL programmatically")
        log(f"  GET  /agent/status/ID  — poll job progress")
        log(f"  GET  /agent/health     — readiness probe")
    # ───────────────────────────────────────────────────────────────────────

    ready.wait(timeout=15)

    if errors:
        log(f"Server thread error: {errors[0]}")
        traceback.print_exc()
        sys.exit(1)

    url = f"http://127.0.0.1:{port}"
    log(f"Server starting on {url}")

    if not wait_for_server(f"{url}/api/health"):
        log("Server failed to start - health check failed")
        sys.exit(1)

    log("Server ready, creating window")

    if sys.platform == "win32":
        try:
            import webview.platforms.edgechromium as edgechromium

            edgechromium.EdgeChromium()
            log("Using EdgeChromium (WebView2)")
        except Exception as e:
            log(f"EdgeChromium not available: {e}")

    api = DesktopAPI()
    window = webview.create_window(
        "GrabTube",
        url,
        js_api=api,
        width=1080,
        height=720,
        min_size=(760, 520),
        background_color="#0b0e14",   # stops the white flash on startup
        text_select=False,
        confirm_close=True,
    )
    api.attach(window)
    webview.start(debug=bool(os.environ.get("GRABTUBE_DEBUG")), private_mode=False,
                  storage_path=str(DATA_DIR / "webview"))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log_file = Path(os.environ.get("TEMP", ".")) / "grabtube_desktop.log"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"FATAL: {e}\n")
            traceback.print_exc(file=f)
        raise
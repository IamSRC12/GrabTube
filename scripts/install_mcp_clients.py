"""Idempotently register GrabTube's standalone stdio MCP server across local AI clients."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_SCRIPT = REPO_ROOT / "backend" / "mcp_server.py"


def resolve_python_exe() -> Path:
    candidates = [
        REPO_ROOT / ".venv" / "Scripts" / "python.exe",
        REPO_ROOT / ".venv" / "bin" / "python",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return Path(sys.executable).resolve()


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object at {path}")
    return data


def _backup_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    backup = path.with_name(f"{path.name}.bak")
    shutil.copy2(path, backup)
    return backup


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _upsert_standard_mcp_servers(path: Path, python_exe: str, server_script: str) -> str:
    data = _load_json(path)
    key = "servers" if "servers" in data and "mcpServers" not in data else "mcpServers"
    servers = data.get(key)
    if not isinstance(servers, dict):
        servers = {}
        data[key] = servers

    desired = {"command": python_exe, "args": [server_script]}
    if servers.get("grabtube") == desired:
        return "unchanged"

    _backup_file(path)
    servers["grabtube"] = desired
    _write_json(path, data)
    return "updated" if path.with_name(f"{path.name}.bak").exists() else "created"


def _upsert_opencode(path: Path, python_exe: str, server_script: str) -> str:
    data = _load_json(path)
    mcp_cfg = data.get("mcp")
    if not isinstance(mcp_cfg, dict):
        mcp_cfg = {}
        data["mcp"] = mcp_cfg

    desired = {
        "type": "local",
        "command": [python_exe, server_script],
        "enabled": True,
    }
    if mcp_cfg.get("grabtube") == desired:
        return "unchanged"

    _backup_file(path)
    mcp_cfg["grabtube"] = desired
    _write_json(path, data)
    return "updated" if path.with_name(f"{path.name}.bak").exists() else "created"


def install_all() -> list[tuple[str, Path, str]]:
    python_exe = str(resolve_python_exe())
    server_script = str(SERVER_SCRIPT.resolve())

    home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
    appdata = Path(os.environ.get("APPDATA") or str(home / "AppData" / "Roaming"))

    targets: list[tuple[str, Path, str]] = [
        ("Workspace (.mcp.json)", REPO_ROOT / ".mcp.json", "standard"),
        ("Antigravity IDE", home / ".gemini" / "config" / "mcp_config.json", "standard"),
        ("Antigravity 2", home / ".gemini" / "antigravity" / "mcp_config.json", "standard"),
        ("Antigravity User", appdata / "Antigravity" / "User" / "mcp.json", "standard"),
        ("Gemini CLI", home / ".gemini" / "settings.json", "standard"),
        ("OpenCode", home / ".config" / "opencode" / "opencode.json", "opencode"),
        ("Claude Desktop", appdata / "Claude" / "claude_desktop_config.json", "standard"),
        ("Claude Code CLI", home / ".claude.json", "standard"),
    ]

    results: list[tuple[str, Path, str]] = []
    for label, path, schema in targets:
        if schema == "opencode":
            status = _upsert_opencode(path, python_exe, server_script)
        else:
            status = _upsert_standard_mcp_servers(path, python_exe, server_script)
        results.append((label, path, status))
    return results


def main() -> None:
    results = install_all()
    for label, path, status in results:
        print(f"[{status}] {label}: {path}")


if __name__ == "__main__":
    main()

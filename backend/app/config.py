"""Central configuration, everything overridable via env / .env file."""
import os
import sys
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _env_files() -> tuple[str, ...]:
    files = [".env", str(Path(__file__).resolve().parents[2] / ".env")]
    if getattr(sys, "frozen", False):
        files.append(str(Path(sys.executable).resolve().with_name(".env")))
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        files.append(str(Path(base) / "GrabTube" / ".env"))
    return tuple(files)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_env_files(), env_file_encoding="utf-8", extra="ignore")

    app_name: str = "GrabTube"
    secret_key: str = "change-me-in-prod"
    download_dir: str = "downloads"  # temp/cache dir for in-progress files
    max_urls_per_batch: int = 25
    rate_limit_per_minute: int = 60
    default_concurrency: int = 3
    probe_cache_ttl: int = 600
    file_ttl_hours: int = 2
    redis_url: str = "redis://localhost:6379/0"
    token_ttl_seconds: int = 3600
    groq_api_key: str = ""  # GROQ_API_KEY in .env. Empty = regex-only extraction
    groq_model: str = "llama-3.1-8b-instant"

    # ---- AI Agent interface --------------------------------------------------
    # Port the dedicated agent listener binds on (127.0.0.1 only).
    # Set to 0 to disable the second listener entirely.
    ai_agent_port: int = 5001
    # Optional shared-secret for the X-Agent-Token header.
    # Leave empty to allow unauthenticated localhost access.
    ai_agent_secret: str = ""


settings = Settings()

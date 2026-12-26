"""Persisted job metadata."""
import datetime
import uuid

from sqlmodel import Field, SQLModel


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class Job(SQLModel, table=True):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    url: str = ""
    video_id: str = ""
    title: str = ""
    uploader: str = ""
    duration: int = 0
    thumbnail: str = ""
    kind: str = "video"  # video | audio
    quality: str = "1080p"  # Best available | 2160p..360p | MP3 320..128 | M4A
    audio_bitrate: str = "192"  # kbps, or "passthrough"
    video_only: bool = False  # mute: video stream without audio
    clip_start: float | None = None  # trim section in seconds (None = from start)
    clip_end: float | None = None  # None = to end
    status: str = "queued"  # queued|downloading|merging|transcoding|paused|done|error|cancelled
    stage: str = "probing"  # probing|downloading|merging|transcoding|done|error
    percent: float = 0.0
    speed: str = ""
    eta: str = ""
    filepath: str = ""
    saved_path: str = ""  # final location in the user's chosen folder ("" = still in cache)
    filesize: int = 0
    error: str = ""
    attempts: int = 0
    created_at: datetime.datetime = Field(default_factory=utcnow)
    updated_at: datetime.datetime = Field(default_factory=utcnow)

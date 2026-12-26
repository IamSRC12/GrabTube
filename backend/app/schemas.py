"""Pydantic schemas for the API surface."""
from pydantic import BaseModel, Field


class ProbeRequest(BaseModel):
    urls: list[str] = Field(min_length=1)


class ProbeErrorItem(BaseModel):
    url: str
    message: str


class ProbeItem(BaseModel):
    video_id: str
    url: str
    title: str = ""
    uploader: str = ""
    duration: int = 0
    thumbnail: str = ""
    heights: list[int] = []
    playlist_title: str = ""
    playlist_index: int = 0
    estimated_sizes: dict[str, int | None] = {}


class ProbeResponse(BaseModel):
    items: list[ProbeItem]
    errors: list[ProbeErrorItem]


class JobCreateIn(BaseModel):
    video_id: str = ""
    url: str
    title: str = ""
    uploader: str = ""
    duration: int = 0
    thumbnail: str = ""
    kind: str = "video"
    quality: str = "1080p"
    audio_bitrate: str = "192"
    video_only: bool = False
    clip_start: float | None = None
    clip_end: float | None = None


class JobsCreate(BaseModel):
    items: list[JobCreateIn] = Field(min_length=1)


class JobRead(BaseModel):
    id: str
    url: str
    video_id: str
    title: str
    uploader: str
    duration: int
    thumbnail: str
    kind: str
    quality: str
    audio_bitrate: str
    video_only: bool = False
    clip_start: float | None = None
    clip_end: float | None = None
    status: str
    stage: str
    percent: float
    speed: str
    eta: str
    filesize: int
    saved_path: str = ""
    error: str
    attempts: int


class ControlIn(BaseModel):
    action: str


class SettingsOut(BaseModel):
    concurrency: int
    max_urls: int


class SettingsIn(BaseModel):
    concurrency: int = Field(ge=1, le=6)


class CookiesIn(BaseModel):
    cookies: str


class ExtractUrlsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)


class ExtractUrlsResponse(BaseModel):
    urls: list[str]
    count: int
    total: int
    source: str  # "ai" | "regex"


class DownloadDirIn(BaseModel):
    path: str = ""


class DownloadDirOut(BaseModel):
    path: str | None


class ValidateDirRequest(BaseModel):
    path: str


class AutoSaveRequest(BaseModel):
    job_ids: list[str] = []
    directory: str | None = None  # None = use the saved download folder
    overwrite: bool = False


class AutoSaveJobResult(BaseModel):
    job_id: str
    saved: bool
    source: str | None = None
    destination: str | None = None
    bytes_copied: int | None = None
    error: str | None = None


class AutoSaveResponse(BaseModel):
    ok: bool
    directory: str
    saved_count: int
    failed_count: int
    results: list[AutoSaveJobResult]
    message: str | None = None

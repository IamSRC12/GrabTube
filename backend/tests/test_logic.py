"""Unit tests: format selection + filename sanitization (no network)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.downloader import (  # noqa: E402
    AUDIO_LABELS,
    QUALITY_HEIGHTS,
    available_heights,
    build_format_selector,
    download_opts_for,
    estimate_sizes,
    postprocessors_for,
    validate_clip,
)
from app.security import friendly_error, sanitize_filename  # noqa: E402


def test_video_format_selectors_map_with_fallback():
    assert build_format_selector("Best available", "video") == "bv*+ba/b"
    assert build_format_selector("1080p", "video") == "bv*[height<=1080]+ba/b[height<=1080]"
    assert build_format_selector("360p", "video") == "bv*[height<=360]+ba/b[height<=360]"
    assert build_format_selector("2160p", "video") == "bv*[height<=2160]+ba/b[height<=2160]"


def test_audio_format_selectors():
    assert build_format_selector("MP3 192", "audio", "192") == "ba/b"
    assert build_format_selector("M4A", "audio", "passthrough") == "ba[ext=m4a]/ba/b"
    pp = postprocessors_for("audio", "320")
    assert pp and pp[0]["preferredcodec"] == "mp3" and pp[0]["preferredquality"] == "320"
    assert postprocessors_for("audio", "passthrough") == []  # fastest path: no re-encode
    assert postprocessors_for("video") == []  # mux only, no re-encode


def test_available_heights_grey_out_logic():
    info = {"formats": [
        {"height": 720, "vcodec": "avc1", "tbr": 2500, "filesize": 50_000_000},
        {"height": 480, "vcodec": "avc1", "tbr": 1200, "filesize": 25_000_000},
        {"height": None, "vcodec": "none", "acodec": "opus", "tbr": 160, "filesize": 8_000_000},
    ]}
    heights = available_heights(info)
    assert heights == [480, 720]
    # UI greys out every label whose height exceeds the max offered:
    offerable = {h for h in heights}
    greyed = [label for label, h in QUALITY_HEIGHTS.items() if h and h not in offerable and all(h > o for o in offerable)]
    assert "2160p" in greyed and "1080p" in greyed and "720p" not in greyed
    sizes = estimate_sizes(info, 600)
    assert sizes["720p"] and sizes["720p"] > 0
    assert sizes["MP3 192"] == 192 * 1000 // 8 * 600


def test_sanitize_filename():
    assert sanitize_filename('My Video: "Best" <Hits> / 2024? *') == "My Video Best Hits 2024"
    assert sanitize_filename("   ...   ") == "video"
    assert sanitize_filename("") == "video"
    long = sanitize_filename("a" * 500)
    assert len(long) <= 120
    assert "/" not in sanitize_filename("a/b\\c") and ":" not in sanitize_filename("a:b")


def test_cookiefile_opt_included_only_when_present(tmp_path, monkeypatch):
    import app.downloader as dl

    monkeypatch.setattr(dl, "COOKIE_FILE", tmp_path / "cookies.txt")
    assert "cookiefile" not in dl._base_opts()
    (tmp_path / "cookies.txt").write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1\tsid\tabc\n")
    assert dl._base_opts()["cookiefile"].endswith("cookies.txt")


def test_friendly_errors():
    assert friendly_error(Exception("ERROR: Private video")) == "This video is private."
    assert friendly_error(Exception("Video unavailable")) == "This video is unavailable or was removed."
    assert "region" in friendly_error(Exception("blocked in your region")).lower()
    assert "retry" in friendly_error(Exception("connection timed out")).lower()
    assert "traceback" not in friendly_error(Exception("line1\nTraceback...\nline3")).lower()


def test_download_opts_clip():
    import app.downloader as dl

    plain = dl.download_opts_for('audio', 'MP3 192', '192', 'abc123')
    assert 'download_ranges' not in plain
    clipped = dl.download_opts_for('audio', 'MP3 192', '192', 'abc123', 10.0, 20.0)
    assert clipped['force_keyframes_at_cuts'] is True
    chapters = list(clipped['download_ranges']({'id': 'x', 'duration': 600}, None))
    assert chapters == [{'start_time': 10.0, 'end_time': 20.0}]
    open_ended = dl.download_opts_for('video', '1080p', '192', 'abc123', 30.0, None)
    chapters = list(open_ended['download_ranges']({'id': 'x', 'duration': 600}, None))
    assert chapters[0]['start_time'] == 30.0 and chapters[0]['end_time'] == float('inf')


def test_validate_clip():
    assert validate_clip(None, None) == (None, None)
    assert validate_clip(10.0, 20.0) == (10.0, 20.0)
    assert validate_clip(None, 45.0) == (0.0, 45.0)
    assert validate_clip(10.0, 9999.0, duration=100) == (10.0, 100)
    with pytest.raises(ValueError):
        validate_clip(20.0, 10.0)
    with pytest.raises(ValueError):
        validate_clip(-5.0, 10.0)
    with pytest.raises(ValueError):
        validate_clip(200.0, None, duration=100)


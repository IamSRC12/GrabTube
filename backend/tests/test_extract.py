"""Link extraction: supported platforms, tracking-param cleanup, de-duplication."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.extract import clean_url, dedupe, regex_urls  # noqa: E402


def test_extracts_youtube_facebook_instagram_and_x():
    text = (
        "yt https://www.youtube.com/watch?v=dQw4w9WgXcQ\n"
        "fb https://www.facebook.com/watch/?v=10153231379946729\n"
        "ig https://www.instagram.com/reel/C8xYzAbCdEf/\n"
        "x https://x.com/NASA/status/2042756933686337713?s=20\n"
        "tw https://twitter.com/NASA/status/2039473910987534599\n"
        "nope https://example.com/page\n"
    )
    urls = regex_urls(text)
    assert "https://www.youtube.com/watch?v=dQw4w9WgXcQ" in urls
    assert "https://www.facebook.com/watch/?v=10153231379946729" in urls
    assert "https://www.instagram.com/reel/C8xYzAbCdEf/" in urls
    assert "https://x.com/NASA/status/2042756933686337713" in urls
    assert "https://twitter.com/NASA/status/2039473910987534599" in urls
    assert not any("example.com" in u for u in urls)


def test_scheme_less_and_messy_punctuation():
    urls = regex_urls("look: x.com/NASA/status/1234567890, and (facebook.com/watch?v=42).")
    assert "https://x.com/NASA/status/1234567890" in urls
    assert "https://facebook.com/watch?v=42" in urls


def test_tracking_params_are_dropped():
    assert clean_url("https://www.instagram.com/reel/abc/?igsh=xyz&utm_source=ig") == "https://www.instagram.com/reel/abc/"
    assert clean_url("https://x.com/NASA/status/123?s=20&t=abc") == "https://x.com/NASA/status/123"
    assert clean_url("https://www.youtube.com/watch?v=abc&si=tracking") == "https://www.youtube.com/watch?v=abc"


def test_duplicates_collapse_across_equivalent_urls():
    urls = dedupe([
        "https://www.youtube.com/watch?v=abc&si=1",
        "https://youtu.be/abc",
        "https://x.com/NASA/status/123?s=20",
        "https://twitter.com/NASA/status/123",
    ])
    assert len(urls) == 2

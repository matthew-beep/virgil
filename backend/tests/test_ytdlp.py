"""yt-dlp for YouTube: which caption track is picked, captions as segments,
yt-dlp's output as SourceItems, how its failures are told apart, and read()
around cache and ledger. yt-dlp itself is never run: extract() is faked, and
its helpers are tested on an anonymised capture. See app/tools/sources/ytdlp.py
and docs/specs/research-sources.md, Milestone 2 §7."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app import fetch_cache, provider_calls
from app.fetch_cache import Cached
from app.tools.sources import ytdlp
from app.tools.sources.items import YouTubeTranscript, YouTubeVideo

FIXTURES = Path(__file__).parent / "fixtures" / "ytdlp"
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
VID = "0Zt3LLgq_2Y"


def run(coro):
    return asyncio.run(coro)


def info() -> dict:
    return json.loads((FIXTURES / "info.json").read_text())


def captions() -> dict:
    return json.loads((FIXTURES / "captions.json3").read_text())


def track(ext="json3"):
    return [{"ext": "srv1", "url": "https://example.com/srv1"}, {"ext": ext, "url": f"https://example.com/{ext}"}]


# ---------------------------------------------------------------- which track


@pytest.mark.parametrize(
    ("language", "manual", "auto", "picked"),
    [
        # English video: its own words, manual first.
        ("en-US", ["en"], ["en-orig", "en"], ("en", None)),
        ("en-US", [], ["en-orig", "en", "fr"], ("en-orig", None)),
        ("en", [], ["en"], ("en", None)),
        (None, [], ["en-orig", "ja"], ("en-orig", None)),
        # Another language: English if there is any, marked translated.
        ("ja", [], ["en-orig", "en", "ja-orig"], ("en-orig", "ja")),
        ("ja", [], ["en", "ja-orig"], ("en", "ja")),
        ("ja", ["en"], ["ja-orig"], ("en", "ja")),
        # No English: the video's own language, not translated.
        ("ja", [], ["ja-orig", "ja"], ("ja-orig", None)),
        ("ja", ["ja"], [], ("ja", None)),
        # Nothing to read.
        ("en-US", [], [], None),
        ("en-US", [], ["fr"], None),
    ],
)
def test_pick_track(language, manual, auto, picked):
    got = ytdlp.pick_track(
        {"language": language, "subtitles": {k: track() for k in manual}, "automatic_captions": {k: track() for k in auto}}
    )
    if picked is None:
        assert got is None
    else:
        key, translated_from = picked
        assert (got.key, got.translated_from, got.url) == (key, translated_from, "https://example.com/json3")


def test_a_track_without_json3_isnt_picked():
    got = ytdlp.pick_track({"language": "en", "subtitles": {"en": track("vtt")}, "automatic_captions": {"en-orig": track()}})
    assert got.key == "en-orig"


# ---------------------------------------------------------------- captions


def test_segments_from_json3():
    segs = ytdlp.segments(captions())
    # The "\n" events that only start a new caption line are dropped.
    assert len(segs) == 6
    assert segs[0] == {"startMs": 200, "durationMs": 4200, "text": "If you think the best basketball shoe of"}
    assert all(s["text"] == s["text"].strip() and "  " not in s["text"] for s in segs)


def test_segments_from_an_empty_or_odd_file():
    assert ytdlp.segments({}) == []
    assert ytdlp.segments({"events": [{"tStartMs": 0}, {"segs": [{"utf8": " "}]}, "junk"]}) == []


# ---------------------------------------------------------------- adapters


def test_video_from_info():
    [video] = ytdlp.adapt_video(ytdlp.trim_info(info()), run_id=None, fetched_at=NOW)
    assert isinstance(video, YouTubeVideo)
    assert video.id == VID and video.url == f"https://www.youtube.com/watch?v={VID}"
    assert video.title == "Top 10 Best Basketball Shoes of 2026"
    assert video.channel.id == "UC_channel_1" and video.channel.name == "user2"
    assert video.author.handle == "@user1" and video.author.display_name == "user2"
    assert video.views == 48 and video.likes == 1 and video.comments is None
    assert video.duration_seconds == 769
    assert video.posted_at == datetime.fromtimestamp(1796494556, UTC)
    assert video.text.startswith("Number 10.") and not video.truncated
    assert video.provider == "ytdlp" and video.resource_key == f"youtube:video:{VID}"


def test_a_video_with_only_an_upload_date():
    raw = {**info(), "timestamp": None, "upload_date": "20261205"}
    [video] = ytdlp.adapt_video(ytdlp.trim_info(raw), run_id=None, fetched_at=NOW)
    assert video.posted_at == datetime(2026, 12, 5, tzinfo=UTC)


def test_trim_info_keeps_only_what_the_adapter_reads():
    raw = {**info(), "formats": [{"url": "https://huge"}] * 50, "automatic_captions": {"en": track()}}
    assert set(ytdlp.trim_info(raw)) <= set(ytdlp.INFO_FIELDS)


def test_transcript_from_segments():
    output = ytdlp.transcript_output(VID, ytdlp.Track("en-orig", "https://x", None), "en-US", captions())
    [t] = ytdlp.adapt_transcript(output, run_id=None, fetched_at=NOW)
    assert isinstance(t, YouTubeTranscript)
    assert t.id == VID and t.parent_id == VID and t.url == f"https://www.youtube.com/watch?v={VID}"
    assert t.text.startswith("If you think the best basketball shoe of 2026 is the one")
    assert "  " not in t.text
    assert len(t.segments) == 6 and t.segments[0].start_ms == 200
    assert t.language == "en" and t.translated_from is None
    assert t.provider == "ytdlp" and t.resource_key == f"youtube:transcript:{VID}"


def test_a_translated_transcript_says_from_what():
    output = ytdlp.transcript_output(VID, ytdlp.Track("en", "https://x", "ja"), "ja", captions())
    [t] = ytdlp.adapt_transcript(output, run_id=None, fetched_at=NOW)
    assert t.language == "en" and t.translated_from == "ja"


def test_captions_with_no_words_are_no_transcript():
    output = ytdlp.transcript_output(VID, ytdlp.Track("en", "https://x", None), "en", {"events": []})
    assert ytdlp.adapt_transcript(output, run_id=None, fetched_at=NOW) == []


# ---------------------------------------------------------------- failures


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("ERROR: [youtube] abc: Sign in to confirm you're not a bot. Use --cookies", "blocked"),
        ("ERROR: [youtube] abc: Video unavailable", "missing"),
        ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", "missing"),
        ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader", "missing"),
        ("ERROR: [youtube] abc: This video is no longer available", "missing"),
        ("ERROR: [youtube] abc: Unable to download API page: HTTP Error 500", "error"),
    ],
)
def test_failures_are_told_apart(message, kind):
    assert ytdlp.failure_kind(message) == kind


def test_the_address_is_built_from_the_id():
    # yt-dlp reads 1,000+ sites; it only ever gets a YouTube watch address.
    assert ytdlp.watch_url(VID) == f"https://www.youtube.com/watch?v={VID}"
    with pytest.raises(ValueError):
        ytdlp.watch_url("https://evil.example/x")
    assert ytdlp.OPTIONS["allowed_extractors"] == ["youtube"]
    assert ytdlp.OPTIONS["skip_download"] is True


# ---------------------------------------------------------------- read()


class Fakes:
    def __init__(self, monkeypatch, *, extract=None, cached=None):
        self.cached = dict(cached or {})  # (endpoint, hash) -> Cached
        self.rows, self.puts, self.extracted = [], [], []
        self._extract = extract
        monkeypatch.setattr(provider_calls, "record", self._record)
        monkeypatch.setattr(fetch_cache, "get", self._get)
        monkeypatch.setattr(fetch_cache, "put", self._put)
        monkeypatch.setattr(ytdlp, "extract", self._run)
        monkeypatch.setattr(ytdlp, "_now", lambda: NOW)

    async def _record(self, **kw):
        self.rows.append(kw)

    async def _get(self, provider, endpoint, input_hash):
        assert provider == "ytdlp"
        return self.cached.get((endpoint, input_hash))

    async def _put(self, provider, endpoint, input_hash, **kw):
        self.puts.append({"provider": provider, "endpoint": endpoint, "input_hash": input_hash, **kw})

    def _run(self, video_id):
        self.extracted.append(video_id)
        if isinstance(self._extract, Exception):
            raise self._extract
        return self._extract


def key(endpoint):
    return provider_calls.input_hash("ytdlp", endpoint, {"video": VID})


def extracted(with_transcript=True, translated_from=None):
    return {
        "video": ytdlp.trim_info(info()),
        "transcript": ytdlp.transcript_output(VID, ytdlp.Track("en-orig", "https://x", translated_from), "en-US", captions())
        if with_transcript else None,
    }


def cached(endpoint, output, empty=False):
    return Cached("ytdlp", endpoint, None if empty else output, empty, None, NOW - timedelta(days=1))


def test_a_miss_runs_ytdlp_once_caches_both_and_writes_one_row(monkeypatch):
    fakes = Fakes(monkeypatch, extract=extracted())
    got = run(ytdlp.read(VID))

    assert fakes.extracted == [VID] and not got.cached
    assert got.video.title == "Top 10 Best Basketball Shoes of 2026" and got.video.fetched_at == NOW
    assert got.transcript.text.startswith("If you think")
    puts = {p["endpoint"]: p for p in fakes.puts}
    assert puts["video"]["input_hash"] == key("video") and puts["video"]["resource_key"] == f"youtube:video:{VID}"
    assert puts["transcript"]["input_hash"] == key("transcript")
    assert puts["transcript"]["resource_key"] == f"youtube:transcript:{VID}" and puts["transcript"]["empty"] is False
    [row] = fakes.rows
    assert row["provider"] == "ytdlp" and row["endpoint"] == "video" and row["input_hash"] == key("video")
    assert row["status"] == "ok" and row["cache_hit"] is False and row["cost_micro_usd"] == 0


def test_a_video_without_captions_caches_the_transcript_as_empty(monkeypatch):
    fakes = Fakes(monkeypatch, extract=extracted(with_transcript=False))
    got = run(ytdlp.read(VID))
    assert got.video is not None and got.transcript is None
    assert {p["endpoint"]: p["empty"] for p in fakes.puts} == {"video": False, "transcript": True}
    assert fakes.rows[0]["status"] == "ok"


def test_a_missing_video_is_cached_and_recorded_as_empty(monkeypatch):
    fakes = Fakes(monkeypatch, extract={"video": None, "transcript": None})
    got = run(ytdlp.read(VID))
    assert got.video is None and got.transcript is None
    assert [(p["endpoint"], p["empty"]) for p in fakes.puts] == [("video", True)]
    assert fakes.rows[0]["status"] == "empty"


def test_a_cache_hit_doesnt_run_ytdlp(monkeypatch):
    out = extracted()
    fakes = Fakes(
        monkeypatch,
        extract=AssertionError("ran"),
        cached={("video", key("video")): cached("video", out["video"]),
                ("transcript", key("transcript")): cached("transcript", out["transcript"])},
    )
    got = run(ytdlp.read(VID))
    assert got.cached and fakes.extracted == [] and fakes.puts == []
    assert got.video.fetched_at == NOW - timedelta(days=1) and got.transcript is not None
    [row] = fakes.rows
    assert row["cache_hit"] is True and row["status"] == "ok"


def test_a_cached_missing_video_is_a_hit(monkeypatch):
    fakes = Fakes(monkeypatch, extract=AssertionError("ran"), cached={("video", key("video")): cached("video", None, empty=True)})
    got = run(ytdlp.read(VID))
    assert got.video is None and got.cached
    assert fakes.rows[0]["status"] == "empty" and fakes.rows[0]["cache_hit"] is True


def test_a_cached_video_without_its_transcript_row_runs_again(monkeypatch):
    out = extracted()
    fakes = Fakes(monkeypatch, extract=out, cached={("video", key("video")): cached("video", out["video"])})
    run(ytdlp.read(VID))
    assert fakes.extracted == [VID]


@pytest.mark.parametrize(("error", "status"), [("blocked", "blocked"), ("error", "error")])
def test_a_failure_is_recorded_then_raised(monkeypatch, error, status):
    fakes = Fakes(monkeypatch, extract=ytdlp.YtdlpError("nope", kind=error))
    with pytest.raises(ytdlp.YtdlpError):
        run(ytdlp.read(VID))
    assert fakes.puts == []
    [row] = fakes.rows
    assert row["status"] == status and row["error"] == "nope" and row["cache_hit"] is False


def test_a_hung_ytdlp_times_out(monkeypatch):
    fakes = Fakes(monkeypatch)

    def slow(video_id):
        import time
        time.sleep(0.5)

    monkeypatch.setattr(ytdlp, "extract", slow)
    monkeypatch.setattr(ytdlp, "TIMEOUT_S", 0.05)
    with pytest.raises(ytdlp.YtdlpError, match="didn't answer"):
        run(ytdlp.read(VID))
    assert fakes.rows[0]["status"] == "error"


def test_turned_off_it_runs_nothing(monkeypatch):
    fakes = Fakes(monkeypatch, extract=AssertionError("ran"))
    monkeypatch.setattr(ytdlp, "enabled", lambda: False)
    with pytest.raises(ytdlp.YtdlpError, match="off"):
        run(ytdlp.read(VID))
    assert fakes.rows == [] and fakes.extracted == []

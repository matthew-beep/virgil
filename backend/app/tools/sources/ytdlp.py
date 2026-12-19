"""YouTube through yt-dlp, run here: a video's details and its captions, free
and about 2 s a video (Monid took 9-11 s and spends quota). See
docs/specs/research-sources.md, Milestone 2 §7.

One extraction gives both: the video's details, and a caption track that is
one plain download (json3, timed segments). Both are cached under provider
"ytdlp" with the same resource_key as Monid's copies. Every extraction writes
one provider_calls row at cost 0, so a run of YouTube's bot checks shows in
the Monitor; the budget gate counts only Monid.

yt-dlp reads 1,000+ sites, so it only ever gets a YouTube watch address built
from an id we parsed, with only its YouTube extractor allowed. It runs without
a JavaScript runtime: that only costs video formats, which are never fetched.
"""

import asyncio
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import yt_dlp

from app import fetch_cache, provider_calls
from app.config import get_settings
from app.tools.sources.items import Author, Channel, Segment, YouTubeTranscript, YouTubeVideo

logger = logging.getLogger("virgil.ytdlp")

PROVIDER = "ytdlp"
# The extraction, captions included. It took 1-2 s in the spike; past this,
# youtube_video falls back to Monid. The thread itself can't be stopped, so
# yt-dlp's own socket timeout ends it soon after.
TIMEOUT_S = 30
_VIDEO_ID = re.compile(r"[\w-]{11}")
# What the adapter reads from yt-dlp's info; the rest (formats, thumbnails,
# caption URLs) is large and short-lived, so it isn't cached.
INFO_FIELDS = (
    "id", "title", "channel", "channel_id", "uploader_id", "view_count", "like_count", "comment_count",
    "duration", "upload_date", "timestamp", "description", "language", "thumbnail", "webpage_url",
)
OPTIONS: dict[str, Any] = {
    "skip_download": True,
    "allowed_extractors": ["youtube"],
    "noplaylist": True,
    "socket_timeout": 15,
    "quiet": True,
    "no_warnings": True,
    # No cookies, no config files, no cache dir: nothing from this machine's
    # yt-dlp setup changes what Virgil gets.
    "ignoreconfig": True,
    "cachedir": False,
}
# yt-dlp's words for a video that isn't there to read.
_MISSING = ("video unavailable", "private video", "has been removed", "no longer available", "not available")
_BLOCKED = ("sign in to confirm", "not a bot")

# One extraction at a time, so YouTube never sees a burst from this address.
_lock = threading.Lock()


class YtdlpError(Exception):
    """yt-dlp couldn't read the video. `kind`: 'blocked' (a bot check) or 'error'."""

    def __init__(self, message: str, *, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Track:
    # Its key in yt-dlp's subtitles or automatic_captions, e.g. "en-orig".
    key: str
    url: str
    # The video's own language when this track is an English translation of it.
    translated_from: str | None


@dataclass(frozen=True)
class Read:
    # None: there's no such video (unknown, private or removed).
    video: YouTubeVideo | None
    # None: no captions to read.
    transcript: YouTubeTranscript | None
    cached: bool


def _now() -> datetime:
    return datetime.now(UTC)


def enabled() -> bool:
    return get_settings().ytdlp_enabled


def watch_url(video_id: str) -> str:
    if not _VIDEO_ID.fullmatch(video_id):
        raise ValueError(f"not a YouTube video id: {video_id!r}")
    return f"https://www.youtube.com/watch?v={video_id}"


def _base(language: str | None) -> str | None:
    return language.split("-")[0].lower() if language else None


def _json3(tracks: dict, key: str) -> str | None:
    return next((f["url"] for f in tracks.get(key) or [] if f.get("ext") == "json3" and f.get("url")), None)


def pick_track(info: dict) -> Track | None:
    """The captions to read: English when there's any, the video's own words
    first, manual before automatic; else the video's own language. English on
    a video in another language is a translation, and says so."""
    manual, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    lang = _base(info.get("language"))
    english = [(manual, "en"), (auto, "en-orig"), (auto, "en")]
    own = [(manual, lang), (auto, f"{lang}-orig"), (auto, lang)] if lang and lang != "en" else []
    for tracks, key in english:
        if url := _json3(tracks, key):
            return Track(key, url, lang if lang and lang != "en" else None)
    for tracks, key in own:
        if url := _json3(tracks, key):
            return Track(key, url, None)
    return None


def segments(captions: dict) -> list[dict[str, Any]]:
    """json3 events as {startMs, durationMs, text}. Events that only break
    the line, or hold no words, are dropped; whitespace is tidied."""
    out = []
    for event in captions.get("events") or []:
        if not isinstance(event, dict) or not event.get("segs"):
            continue
        text = " ".join("".join(s.get("utf8", "") for s in event["segs"] if isinstance(s, dict)).split())
        if text:
            out.append({"startMs": event.get("tStartMs", 0), "durationMs": event.get("dDurationMs", 0), "text": text})
    return out


def trim_info(info: dict) -> dict[str, Any]:
    return {k: info.get(k) for k in INFO_FIELDS}


def transcript_output(video_id: str, track: Track, video_language: str | None, captions: dict) -> dict[str, Any]:
    """What's cached for a transcript: the track it came from and its segments."""
    return {
        "videoId": video_id,
        "track": track.key,
        "language": _base(track.key.removesuffix("-orig")) or _base(video_language),
        "translatedFrom": track.translated_from,
        "segments": segments(captions),
    }


def failure_kind(message: str) -> str:
    """'blocked' for a bot check, 'missing' for a video that isn't there,
    'error' for anything else."""
    low = message.lower()
    if any(w in low for w in _BLOCKED):
        return "blocked"
    if any(w in low for w in _MISSING):
        return "missing"
    return "error"


def extract(video_id: str) -> dict[str, Any]:
    """Run yt-dlp (blocking): {"video": trimmed info, "transcript": output}
    with either None when there's no video or no captions. Raises YtdlpError."""
    with _lock, yt_dlp.YoutubeDL({**OPTIONS, "logger": _QuietLog()}) as ydl:
        try:
            info = ydl.extract_info(watch_url(video_id), download=False)
        except yt_dlp.utils.DownloadError as exc:
            kind = failure_kind(str(exc))
            if kind == "missing":
                return {"video": None, "transcript": None}
            raise YtdlpError(str(exc)[:300], kind=kind) from None
        if not isinstance(info, dict) or not info.get("id"):
            raise YtdlpError("yt-dlp gave no video details")
        track = pick_track(info)
        transcript = None
        if track is not None:
            try:
                captions = json.loads(ydl.urlopen(track.url).read())
            except Exception as exc:
                raise YtdlpError(f"captions didn't download: {type(exc).__name__}") from None
            transcript = transcript_output(video_id, track, info.get("language"), captions)
        return {"video": trim_info(info), "transcript": transcript}


class _QuietLog:
    """yt-dlp's messages into our log: errors and real warnings, not the
    notice that there's no JavaScript runtime (harmless here)."""

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        if "JavaScript runtime" not in msg:
            logger.warning("yt-dlp: %s", msg[:300])

    def error(self, msg: str) -> None:
        logger.info("yt-dlp: %s", msg[:300])


# ---------------------------------------------------------------- adapters


def _posted(raw: dict) -> datetime | None:
    if isinstance(raw.get("timestamp"), (int, float)):
        return datetime.fromtimestamp(raw["timestamp"], UTC)
    if isinstance(raw.get("upload_date"), str) and len(raw["upload_date"]) == 8:
        return datetime.strptime(raw["upload_date"], "%Y%m%d").replace(tzinfo=UTC)
    return None


def adapt_video(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[YouTubeVideo]:
    if not isinstance(output, dict) or not output.get("id"):
        return []
    vid = str(output["id"])
    handle = output.get("uploader_id") or output.get("channel")
    return [
        YouTubeVideo(
            id=vid,
            url=output.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}",
            text=output.get("description") or "",
            posted_at=_posted(output),
            provider=PROVIDER,
            run_id=run_id,
            fetched_at=fetched_at,
            author=Author(handle=handle, display_name=output.get("channel")) if handle else None,
            likes=output.get("like_count"),
            comments=output.get("comment_count"),
            thumbnail_url=output.get("thumbnail"),
            title=output.get("title"),
            channel=Channel(id=output["channel_id"], name=output.get("channel")) if output.get("channel_id") else None,
            views=output.get("view_count"),
            duration_seconds=output.get("duration"),
        )
    ]


def adapt_transcript(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[YouTubeTranscript]:
    if not isinstance(output, dict) or not output.get("videoId") or not output.get("segments"):
        return []
    vid = str(output["videoId"])
    segs = [Segment(start_ms=s["startMs"], duration_ms=s["durationMs"], text=s["text"]) for s in output["segments"]]
    return [
        YouTubeTranscript(
            id=vid,
            parent_id=vid,
            url=f"https://www.youtube.com/watch?v={vid}",
            text=" ".join(s.text for s in segs),
            language=output.get("language"),
            translated_from=output.get("translatedFrom"),
            segments=segs,
            provider=PROVIDER,
            run_id=run_id,
            fetched_at=fetched_at,
        )
    ]


# ---------------------------------------------------------------- read


async def read(video_id: str) -> Read:
    """A video's details and transcript: from the cache, else yt-dlp. Raises
    YtdlpError when yt-dlp is off or fails (after recording the failure), so
    the caller can try Monid."""
    vkey = provider_calls.input_hash(PROVIDER, "video", {"video": video_id})
    tkey = provider_calls.input_hash(PROVIDER, "transcript", {"video": video_id})
    row = {"provider": PROVIDER, "endpoint": "video", "input_hash": vkey, "cost_micro_usd": 0, "cache_hit": False}
    started = time.perf_counter()

    def elapsed() -> int:
        return round((time.perf_counter() - started) * 1000)

    hit = await fetch_cache.get(PROVIDER, "video", vkey)
    thit = await fetch_cache.get(PROVIDER, "transcript", tkey) if hit is not None and not hit.empty else None
    if hit is not None and (hit.empty or thit is not None):
        video = [] if hit.empty else adapt_video(hit.output, run_id=None, fetched_at=hit.fetched_at)
        transcript = [] if thit is None or thit.empty else adapt_transcript(thit.output, run_id=None, fetched_at=thit.fetched_at)
        await provider_calls.record(
            **{**row, "cache_hit": True}, status="empty" if hit.empty else "ok", latency_ms=elapsed(),
            usage={"transcript": bool(transcript)},
        )
        return Read(video[0] if video else None, transcript[0] if transcript else None, cached=True)

    if not enabled():
        raise YtdlpError("yt-dlp is turned off (YTDLP_ENABLED)")

    try:
        out = await asyncio.wait_for(asyncio.to_thread(extract, video_id), TIMEOUT_S)
    except TimeoutError:
        await provider_calls.record(**row, status="error", latency_ms=elapsed(), error=f"didn't answer in {TIMEOUT_S} s")
        raise YtdlpError(f"yt-dlp didn't answer in {TIMEOUT_S} s") from None
    except YtdlpError as exc:
        await provider_calls.record(
            **row, status="blocked" if exc.kind == "blocked" else "error", latency_ms=elapsed(), error=str(exc)
        )
        raise

    now = _now()
    video = adapt_video(out["video"], run_id=None, fetched_at=now) if out["video"] else []
    transcript = adapt_transcript(out["transcript"], run_id=None, fetched_at=now) if out["transcript"] else []
    await fetch_cache.put(
        PROVIDER, "video", vkey, output=out["video"], empty=not video, resource_key=f"youtube:video:{video_id}"
    )
    if video:
        await fetch_cache.put(
            PROVIDER, "transcript", tkey, output=out["transcript"], empty=not transcript,
            resource_key=f"youtube:transcript:{video_id}",
        )
    await provider_calls.record(
        **row, status="ok" if video else "empty", latency_ms=elapsed(),
        usage={"transcript": bool(transcript), "track": (out["transcript"] or {}).get("track")},
    )
    return Read(video[0] if video else None, transcript[0] if transcript else None, cached=False)

"""Monid's raw outputs as SourceItems: one pure function per endpoint. See
docs/specs/research-sources.md, Milestone 2 §5, and app/tools/sources/items.py.

Written against the spike's captures (tests/fixtures/monid/adapters/). Each
takes the run's `output` and returns a list of one item class; an empty or
missing output is []. A field Monid leaves out becomes None, never an error;
a list entry with no id is skipped, since an item without one can't be cited
or cached.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.tools.sources.items import (
    Author,
    Channel,
    RedditComment,
    RedditPost,
    Segment,
    SourceItem,
    TikTokComment,
    TikTokTranscript,
    TikTokVideo,
    YouTubeComment,
    YouTubeTranscript,
    YouTubeVideo,
)

PROVIDER = "monid"
# Reddit's bot: its comment on every post is boilerplate, not opinion.
REDDIT_BOTS = {"AutoModerator"}

Adapter = Callable[..., list[SourceItem]]


# ---------------------------------------------------------------- shared pieces


def _items(output: Any, key: str) -> list[dict]:
    """The list under `key`, or [] when the output is empty or not that shape."""
    if not isinstance(output, dict):
        return []
    return [x for x in output.get(key) or [] if isinstance(x, dict) and x.get("id")]


def _one(output: Any) -> list[dict]:
    """A single-object output as a one-item list (none if empty)."""
    return [output] if isinstance(output, dict) and output.get("id") else []


def _author(raw: Any) -> Author | None:
    """Posts and videos give {handle, displayName}; comments give a plain string."""
    if isinstance(raw, dict) and raw.get("handle"):
        return Author(handle=raw["handle"], display_name=raw.get("displayName"))
    if isinstance(raw, str) and raw:
        return Author(handle=raw)
    return None


def _common(raw: dict, run_id: str | None, fetched_at: datetime, *, url: str | None = None) -> dict[str, Any]:
    """Fields every item has. `url`: one we built, when Monid gives none."""
    return {
        "id": str(raw["id"]),
        "url": url or raw.get("url"),
        "text": raw.get("text") or "",
        "posted_at": raw.get("postedAt"),
        "provider": PROVIDER,
        "run_id": run_id,
        "fetched_at": fetched_at,
    }


def _content(raw: dict) -> dict[str, Any]:
    """Fields every post and video has."""
    return {
        "author": _author(raw.get("author")),
        "likes": raw.get("likes"),
        "comments": raw.get("comments"),
        "thumbnail_url": raw.get("thumbnailUrl"),
    }


def _comment(raw: dict, parent_id: str) -> dict[str, Any]:
    return {
        "parent_id": parent_id,
        "author": _author(raw.get("author")),
        "likes": raw.get("likes"),
        "replies": raw.get("replies"),
    }


def _segments(output: dict) -> list[Segment]:
    return [
        Segment(start_ms=s["startMs"], duration_ms=s["durationMs"], text=s.get("text") or "")
        for s in output.get("segments") or []
        if isinstance(s, dict) and "startMs" in s and "durationMs" in s
    ]


# ---------------------------------------------------------------- reddit


def _reddit_post(raw: dict, run_id: str | None, fetched_at: datetime) -> RedditPost:
    return RedditPost(
        **_common(raw, run_id, fetched_at),
        **_content(raw),
        title=raw.get("title"),
        subreddit=raw.get("subreddit"),
        upvote_ratio=raw.get("upvoteRatio"),
    )


def reddit_search(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[RedditPost]:
    # Search returns each post's full text, so nothing is truncated.
    return [_reddit_post(p, run_id, fetched_at) for p in _items(output, "posts")]


def reddit_post(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[RedditPost]:
    return [_reddit_post(p, run_id, fetched_at) for p in _one(output)]


def reddit_comments(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[RedditComment]:
    if not isinstance(output, dict) or not output.get("postId"):
        return []
    post_id = str(output["postId"])
    return [
        RedditComment(
            # Monid gives no comment link; Reddit resolves this short form.
            **_common(c, run_id, fetched_at, url=f"https://www.reddit.com/comments/{post_id}/_/{c['id']}/"),
            **_comment(c, post_id),
            reply_to=c.get("parentId"),
            depth=c.get("depth"),
        )
        for c in _items(output, "comments")
        if c.get("author") not in REDDIT_BOTS
    ]


# ---------------------------------------------------------------- youtube


def _youtube_video(raw: dict, run_id: str | None, fetched_at: datetime, *, truncated: bool) -> YouTubeVideo:
    channel = raw.get("channel")
    return YouTubeVideo(
        **_common(raw, run_id, fetched_at),
        **_content(raw),
        truncated=truncated,
        title=raw.get("title"),
        channel=Channel(id=channel["id"], name=channel.get("name")) if isinstance(channel, dict) and channel.get("id") else None,
        views=raw.get("views"),
        duration_seconds=raw.get("durationSeconds"),
    )


def youtube_search(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[YouTubeVideo]:
    # Search cuts descriptions to ~100 characters; youtube_video has them whole.
    return [_youtube_video(v, run_id, fetched_at, truncated=True) for v in _items(output, "videos")]


def youtube_video(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[YouTubeVideo]:
    return [_youtube_video(v, run_id, fetched_at, truncated=False) for v in _one(output)]


def youtube_comments(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[YouTubeComment]:
    if not isinstance(output, dict) or not output.get("videoId"):
        return []
    video_id = str(output["videoId"])
    return [
        YouTubeComment(
            # YouTube highlights the comment at the top of the watch page.
            **_common(c, run_id, fetched_at, url=f"https://www.youtube.com/watch?v={video_id}&lc={c['id']}"),
            **_comment(c, video_id),
        )
        for c in _items(output, "comments")
    ]


def youtube_transcript(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[YouTubeTranscript]:
    if not isinstance(output, dict) or not output.get("videoId") or not output.get("text"):
        return []
    video_id = str(output["videoId"])
    return [
        YouTubeTranscript(
            id=video_id,
            parent_id=video_id,
            url=f"https://www.youtube.com/watch?v={video_id}",
            text=output["text"],
            language=output.get("language"),
            segments=_segments(output),
            provider=PROVIDER,
            run_id=run_id,
            fetched_at=fetched_at,
        )
    ]


# ---------------------------------------------------------------- tiktok


def _tiktok_video(raw: dict, run_id: str | None, fetched_at: datetime) -> TikTokVideo:
    return TikTokVideo(
        **_common(raw, run_id, fetched_at),
        **_content(raw),
        views=raw.get("views"),
        shares=raw.get("shares"),
        duration_seconds=raw.get("durationSeconds"),
        hashtags=[h for h in raw.get("hashtags") or [] if isinstance(h, str)],
    )


def tiktok_search(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[TikTokVideo]:
    return [_tiktok_video(v, run_id, fetched_at) for v in _items(output, "videos")]


def tiktok_video(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[TikTokVideo]:
    return [_tiktok_video(v, run_id, fetched_at) for v in _one(output)]


def tiktok_comments(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[TikTokComment]:
    if not isinstance(output, dict) or not output.get("videoId"):
        return []
    video_id = str(output["videoId"])
    # TikTok has no link to a single comment: url stays None.
    return [TikTokComment(**_common(c, run_id, fetched_at), **_comment(c, video_id)) for c in _items(output, "comments")]


def tiktok_transcript(output: Any, *, run_id: str | None, fetched_at: datetime) -> list[TikTokTranscript]:
    if not isinstance(output, dict) or not output.get("videoId") or not output.get("text"):
        return []
    video_id = str(output["videoId"])
    return [
        TikTokTranscript(
            id=video_id,
            parent_id=video_id,
            # Monid gives no author here, and a TikTok URL needs one; the
            # video item has the link.
            url=None,
            text=output["text"],
            language=output.get("language"),
            segments=_segments(output),
            provider=PROVIDER,
            run_id=run_id,
            fetched_at=fetched_at,
        )
    ]


# ---------------------------------------------------------------- by endpoint


MONID_ADAPTERS: dict[str, Adapter] = {
    "/free/reddit/search": reddit_search,
    "/free/reddit/post": reddit_post,
    "/free/reddit/comments": reddit_comments,
    "/free/youtube/search": youtube_search,
    "/free/youtube/video": youtube_video,
    "/free/youtube/comments": youtube_comments,
    "/free/youtube/transcript": youtube_transcript,
    "/free/tiktok/search": tiktok_search,
    "/free/tiktok/video": tiktok_video,
    "/free/tiktok/comments": tiktok_comments,
    "/free/tiktok/transcript": tiktok_transcript,
}

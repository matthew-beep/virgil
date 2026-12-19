"""youtube_video: a YouTube video's details and its transcript, in parts. See
docs/specs/research-sources.md, Milestone 2 §6."""

import re
from typing import Any

from app.tools.base import Tool
from app.tools.sources import fetch
from app.tools.sources.items import YouTubeVideo

# Enough to see sponsors and chapters; the transcript is what matters.
DESCRIPTION_CHARS = 1500

_IN_LINK = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/|/live/)([\w-]{11})(?![\w-])")
_BARE = re.compile(r"[\w-]{11}")


def video_id(video: str) -> str | None:
    """A video's id from its link or id, or None if it's neither."""
    video = video.strip()
    if match := _IN_LINK.search(video):
        return match.group(1)
    return video if _BARE.fullmatch(video) else None


def _video(video: YouTubeVideo) -> dict[str, Any]:
    return {
        "provider": video.provider,
        "url": video.url or f"https://www.youtube.com/watch?v={video.id}",
        "title": video.title,
        "date": fetch.day(video.posted_at),
        "channel": (video.channel.name if video.channel else None) or fetch.handle(video.author),
        "views": video.views,
        "likes": video.likes,
        "comment_count": video.comments,
        "duration_seconds": video.duration_seconds,
    }


async def youtube_video(video: str, start: int = 0) -> dict[str, Any]:
    start = max(0, int(start))
    vid = video_id(video)
    asked = vid or video.strip()

    got, transcript = await fetch.together(
        fetch.monid_fetch("/free/youtube/video", {"video": asked}, resource_key=f"youtube:video:{vid}" if vid else None),
        fetch.monid_fetch(
            "/free/youtube/transcript", {"video": asked}, resource_key=f"youtube:transcript:{vid}" if vid else None
        ),
    )
    if isinstance(got, fetch.Refused):
        return got.content()
    if not got.items:
        raise fetch.SourceError("No YouTube video there: it's unknown, private or removed")
    the_video = got.items[0]
    head = _video(the_video)
    if start == 0:
        head["description"] = fetch.clip(the_video.text, DESCRIPTION_CHARS)
        fetch.fit(head, "description", fetch.HEAD_MAX_CHARS)
    return fetch.transcript_part(head, transcript, start, missing="This video has no captions.")


TOOLS = [
    Tool(
        name="youtube_video",
        description=(
            "Read a YouTube video: its title, channel, description and the transcript of what's said. Use "
            "it for any youtube.com or youtu.be link instead of fetch_page. Long transcripts come in parts: "
            "ask again with start= as the result says."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "video": {"type": "string", "description": "The video's link or 11-character id"},
                "start": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Transcript character to start from, for the next part",
                },
            },
            "required": ["video"],
            "additionalProperties": False,
        },
        run=youtube_video,
        mutating=False,
        provenance="web",
        citation=fetch.cite,
    ),
]

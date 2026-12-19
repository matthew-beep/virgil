"""tiktok_video: a TikTok video's details and a transcript of its speech, in
parts. See docs/specs/research-sources.md, Milestone 2 §6."""

import re
from typing import Any

from app.tools.base import Tool
from app.tools.sources import fetch
from app.tools.sources.items import TikTokVideo

# A caption standing in for a title, in the list of sources under a reply.
TITLE_CHARS = 80

_IN_LINK = re.compile(r"/video/(\d+)")
_BARE = re.compile(r"\d{15,25}")


def video_id(video: str) -> str | None:
    """A video's numeric id from its link or id, or None if it's neither (a
    short vm.tiktok.com link, which Monid resolves itself)."""
    video = video.strip()
    if match := _IN_LINK.search(video):
        return match.group(1)
    return video if _BARE.fullmatch(video) else None


def _video(video: TikTokVideo) -> dict[str, Any]:
    author = fetch.handle(video.author)
    first_line = video.text.strip().split("\n", 1)[0]
    return {
        "provider": video.provider,
        "url": video.url or (f"https://www.tiktok.com/@{author}/video/{video.id}" if author else None),
        # TikTok has no titles: the caption's first line, or who posted it.
        "title": fetch.clip(first_line, TITLE_CHARS) if first_line else f"TikTok by @{author}",
        "date": fetch.day(video.posted_at),
        "author": author,
        "views": video.views,
        "likes": video.likes,
        "comment_count": video.comments,
        "shares": video.shares,
        "duration_seconds": video.duration_seconds,
    }


async def tiktok_video(video: str, start: int = 0) -> dict[str, Any]:
    start = max(0, int(start))
    vid = video_id(video)
    asked = vid or video.strip()

    got = await fetch.monid_fetch("/free/tiktok/video", {"video": asked}, resource_key=f"tiktok:video:{vid}" if vid else None)
    if isinstance(got, fetch.Refused):
        return got.content()
    if not got.items:
        raise fetch.SourceError("No TikTok video there: it's unknown, private or removed")
    the_video = got.items[0]
    head = _video(the_video)
    if start == 0:
        head["caption"] = the_video.text
        head["hashtags"] = the_video.hashtags
    return await fetch.transcript_part(
        head, "/free/tiktok/transcript", asked, f"tiktok:transcript:{vid}" if vid else None, start,
        missing="No speech in this video to transcribe.",
    )


TOOLS = [
    Tool(
        name="tiktok_video",
        description=(
            "Read a TikTok video: its caption, who posted it, and a transcript of what's said. Use it for "
            "any tiktok.com link instead of fetch_page. Long transcripts come in parts: ask again with "
            "start= as the result says."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "video": {"type": "string", "description": "The video's link or numeric id"},
                "start": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Transcript character to start from, for the next part",
                },
            },
            "required": ["video"],
            "additionalProperties": False,
        },
        run=tiktok_video,
        mutating=False,
        provenance="web",
        citation=fetch.cite,
    ),
]

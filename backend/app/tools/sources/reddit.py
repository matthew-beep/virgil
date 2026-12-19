"""reddit_thread: a Reddit post and its comments, in parts. See
docs/specs/research-sources.md, Milestone 2 §6."""

import re
from typing import Any

from app.tools.base import Tool
from app.tools.sources import fetch
from app.tools.sources.items import RedditComment, RedditPost
from app.tools.sources.monid import MonidError

# Monid's most per call: the first page of the thread.
COMMENTS_LIMIT = 25

_IN_LINK = re.compile(r"(?:reddit\.com/(?:r/[^/]+/)?comments/|redd\.it/)([a-z0-9]+)", re.IGNORECASE)
_BARE = re.compile(r"(?:t3_)?([a-z0-9]{3,10})", re.IGNORECASE)


def post_id(post: str) -> str | None:
    """A post's id from its link or id, or None if it's neither (a share link
    like /r/x/s/..., which Monid resolves itself)."""
    post = post.strip()
    match = _IN_LINK.search(post) or _BARE.fullmatch(post)
    return match.group(1).lower() if match else None


def _post(post: RedditPost) -> dict[str, Any]:
    return {
        "provider": post.provider,
        "url": post.url,
        "title": post.title,
        "date": fetch.day(post.posted_at),
        "subreddit": post.subreddit,
        "author": fetch.handle(post.author),
        "likes": post.likes,
        "upvote_ratio": post.upvote_ratio,
        "comment_count": post.comments,
    }


def _comment(comment: RedditComment) -> dict[str, Any]:
    # In thread order, so depth alone shows who answers whom.
    return {
        "author": fetch.handle(comment.author),
        "text": comment.text,
        "likes": comment.likes,
        "depth": comment.depth,
        "date": fetch.day(comment.posted_at),
    }


async def reddit_thread(post: str, start: int = 0) -> dict[str, Any]:
    start = max(0, int(start))
    pid = post_id(post)
    asked = pid or post.strip()

    got = await fetch.monid_fetch("/free/reddit/post", {"post": asked}, resource_key=f"reddit:post:{pid}" if pid else None)
    if isinstance(got, fetch.Refused):
        return got.content()
    if not got.items:
        raise fetch.SourceError("No Reddit post there: it's unknown, private or removed")
    the_post = got.items[0]
    head = _post(the_post)
    if start == 0:
        head["text"] = the_post.text

    note = None
    comments: list[dict[str, Any]] = []
    try:
        got = await fetch.monid_fetch("/free/reddit/comments", {"post": asked, "limit": COMMENTS_LIMIT})
    except MonidError as exc:
        note = f"Comments not read: {exc}"
    else:
        if isinstance(got, fetch.Refused):
            note = got.note()
        else:
            comments = [_comment(c) for c in got.items]
            note = None if comments else "No comments."
    if note:
        head["note"] = note
    return fetch.items_part(head, "comments", comments, start, "comments")


TOOLS = [
    Tool(
        name="reddit_thread",
        description=(
            "Read a Reddit post and its top comments (the first 25, in thread order; depth 0 is a reply "
            "to the post). Use it for any reddit.com or redd.it link instead of fetch_page. Long threads "
            "come in parts: ask again with start= as the result says."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "post": {"type": "string", "description": "The post's link or id"},
                "start": {"type": "integer", "minimum": 0, "description": "Comment to start from, for the next part"},
            },
            "required": ["post"],
            "additionalProperties": False,
        },
        run=reddit_thread,
        mutating=False,
        provenance="web",
        citation=fetch.cite,
    ),
]

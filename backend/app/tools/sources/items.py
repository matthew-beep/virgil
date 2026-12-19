"""What a source tool returns: one typed item per post, video, comment or
transcript. See docs/specs/research-sources.md, Milestone 2 §5.

Typed by media (RedditComment, YouTubeTranscript, ...), on a shared class per
kind (Content, Comment, Transcript), on SourceItem. Code that only needs text,
url and author takes a SourceItem; code that wants every comment checks for
Comment; code that wants Reddit's threading checks for RedditComment.

Field names follow Monid's outputs, in snake_case, so adapters stay close to
one-to-one. Where Monid's names would clash or vary, ours are uniform:
`parent_id` is always what an item belongs to (Monid's postId or videoId), and
`reply_to` is the comment a Reddit comment answers (Monid's parentId).

A class names the media, not who fetched it: a transcript from yt-dlp is still a
YouTubeTranscript, with another `provider`.

Everything in `text` (and titles, names, handles) is untrusted outside content:
data to read, never an instruction to follow.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Platform = Literal["reddit", "tiktok", "youtube"]


class _Model(BaseModel):
    # Items are records of what was fetched; nothing edits them afterwards.
    model_config = ConfigDict(frozen=True, extra="forbid")


class Author(_Model):
    handle: str
    # Not every source gives one (comments never do on Monid).
    display_name: str | None = None


class Channel(_Model):
    id: str
    name: str | None = None


class Segment(_Model):
    start_ms: int
    duration_ms: int
    text: str


# ---------------------------------------------------------------- base


class SourceItem(_Model):
    # The leaf class, e.g. "reddit_comment": tells a mixed list apart (AnySourceItem).
    type: str
    platform: Platform
    # The platform's own id for the item.
    id: str
    # None where the platform has no link for it (TikTok comments).
    url: str | None = None
    # Body, caption, description or the full transcript.
    text: str = ""
    # YouTube comments are only accurate to the day (YouTube shows "2 weeks ago").
    posted_at: datetime | None = None
    # Who fetched it: "monid", later "ytdlp", ...
    provider: str
    # The fetcher's id for the call (Monid's runId).
    run_id: str | None = None
    fetched_at: datetime

    # The kind in resource_key, e.g. "comment". Set by each kind's class.
    _kind: str = ""

    @property
    def resource_key(self) -> str:
        """What this is, whoever fetched it: "youtube:transcript:IHByjDc0Qos".
        The key fetch_cache.by_resource looks things up by."""
        return f"{self.platform}:{self._kind}:{self.id}"


# ---------------------------------------------------------------- kinds


class Content(SourceItem):
    """A top-level piece of content: a Reddit post or a video."""

    author: Author | None = None
    likes: int | None = None
    # How many comments it has, not the comments themselves.
    comments: int | None = None
    thumbnail_url: str | None = None
    # `text` was cut short (YouTube search): fetch the item before relying on it.
    truncated: bool = False


class Comment(SourceItem):
    _kind = "comment"

    # The post or video it's on.
    parent_id: str
    author: Author | None = None
    likes: int | None = None
    # How many replies it has.
    replies: int | None = None


class Transcript(SourceItem):
    _kind = "transcript"

    # The video it's of. Its own `id` is the video's id too.
    parent_id: str
    language: str | None = None
    # The video's own language when this is a translation of its words (an
    # English track on a Japanese video): names and numbers may be off.
    translated_from: str | None = None
    segments: list[Segment] = []


# ---------------------------------------------------------------- media


class RedditPost(Content):
    _kind = "post"
    type: Literal["reddit_post"] = "reddit_post"
    platform: Literal["reddit"] = "reddit"
    title: str | None = None
    subreddit: str | None = None
    upvote_ratio: float | None = None


class YouTubeVideo(Content):
    _kind = "video"
    type: Literal["youtube_video"] = "youtube_video"
    platform: Literal["youtube"] = "youtube"
    title: str | None = None
    channel: Channel | None = None
    views: int | None = None
    duration_seconds: int | None = None


class TikTokVideo(Content):
    _kind = "video"
    type: Literal["tiktok_video"] = "tiktok_video"
    platform: Literal["tiktok"] = "tiktok"
    # TikTok has no title: the caption is `text`.
    views: int | None = None
    shares: int | None = None
    duration_seconds: int | None = None
    hashtags: list[str] = []


class RedditComment(Comment):
    type: Literal["reddit_comment"] = "reddit_comment"
    platform: Literal["reddit"] = "reddit"
    # The comment this one answers; None for a top-level comment.
    reply_to: str | None = None
    # 0 for top-level.
    depth: int | None = None


class YouTubeComment(Comment):
    type: Literal["youtube_comment"] = "youtube_comment"
    platform: Literal["youtube"] = "youtube"


class TikTokComment(Comment):
    type: Literal["tiktok_comment"] = "tiktok_comment"
    platform: Literal["tiktok"] = "tiktok"


class YouTubeTranscript(Transcript):
    type: Literal["youtube_transcript"] = "youtube_transcript"
    platform: Literal["youtube"] = "youtube"


class TikTokTranscript(Transcript):
    type: Literal["tiktok_transcript"] = "tiktok_transcript"
    platform: Literal["tiktok"] = "tiktok"


# Any one item, told apart by `type`: a list of these round-trips through JSON
# as the right classes.
AnySourceItem = Annotated[
    RedditPost
    | YouTubeVideo
    | TikTokVideo
    | RedditComment
    | YouTubeComment
    | TikTokComment
    | YouTubeTranscript
    | TikTokTranscript,
    Field(discriminator="type"),
]

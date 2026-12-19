"""Monid outputs as SourceItems: each adapter against a trimmed, anonymised
capture from the spike. No network. See app/tools/sources/adapters.py,
app/tools/sources/items.py and docs/specs/research-sources.md, Milestone 2 §5."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from app.tools.sources import adapters
from app.tools.sources.items import (
    AnySourceItem,
    Author,
    Comment,
    Content,
    RedditComment,
    RedditPost,
    SourceItem,
    TikTokComment,
    TikTokTranscript,
    TikTokVideo,
    Transcript,
    YouTubeComment,
    YouTubeTranscript,
    YouTubeVideo,
)

FIXTURES = Path(__file__).parent / "fixtures" / "monid" / "adapters"
FETCHED = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
RUN = "01M9TEST"


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


CAPTURE = object()


def adapt(endpoint: str, output=CAPTURE):
    """The endpoint's adapter on `output`, or on its fixture when none is given."""
    name = endpoint.removeprefix("/free/").replace("/", "_")
    output = fixture(name) if output is CAPTURE else output
    return adapters.MONID_ADAPTERS[endpoint](output, run_id=RUN, fetched_at=FETCHED)


# ---------------------------------------------------------------- every endpoint

EXPECTED = {
    # endpoint: (class, items) — Reddit comments lose AutoModerator.
    "/free/reddit/search": (RedditPost, 3),
    "/free/reddit/post": (RedditPost, 1),
    "/free/reddit/comments": (RedditComment, 3),
    "/free/youtube/search": (YouTubeVideo, 3),
    "/free/youtube/video": (YouTubeVideo, 1),
    "/free/youtube/comments": (YouTubeComment, 3),
    "/free/youtube/transcript": (YouTubeTranscript, 1),
    "/free/tiktok/search": (TikTokVideo, 3),
    "/free/tiktok/video": (TikTokVideo, 1),
    "/free/tiktok/comments": (TikTokComment, 3),
    "/free/tiktok/transcript": (TikTokTranscript, 1),
}


def test_an_adapter_for_every_pinned_endpoint():
    assert set(adapters.MONID_ADAPTERS) == set(EXPECTED)


@pytest.mark.parametrize(("endpoint", "expected"), EXPECTED.items())
def test_each_capture_adapts(endpoint, expected):
    cls, count = expected
    items = adapt(endpoint)
    assert len(items) == count
    for item in items:
        assert type(item) is cls
        assert item.id and item.provider == "monid" and item.run_id == RUN and item.fetched_at == FETCHED
        # Every item survives a round trip as itself.
        assert TypeAdapter(AnySourceItem).validate_json(item.model_dump_json()) == item


@pytest.mark.parametrize("endpoint", EXPECTED)
@pytest.mark.parametrize("output", [None, {}, [], "", {"posts": None, "videos": [], "comments": []}])
def test_empty_output_is_no_items(endpoint, output):
    assert adapt(endpoint, output) == []


# ---------------------------------------------------------------- the shared kinds


def test_items_sort_into_kinds():
    assert all(isinstance(i, Content) for i in adapt("/free/reddit/post") + adapt("/free/tiktok/video"))
    assert all(isinstance(i, Comment) for i in adapt("/free/youtube/comments") + adapt("/free/reddit/comments"))
    assert all(isinstance(i, Transcript) for i in adapt("/free/tiktok/transcript"))


@pytest.mark.parametrize(
    ("endpoint", "key"),
    [
        ("/free/reddit/post", "reddit:post:1xr8dci"),
        ("/free/reddit/comments", "reddit:comment:19scea3c9r51f"),
        ("/free/youtube/video", "youtube:video:IHByjDc0Qos"),
        ("/free/youtube/transcript", "youtube:transcript:IHByjDc0Qos"),
        ("/free/tiktok/video", "tiktok:video:7698807136528207135"),
        ("/free/tiktok/comments", "tiktok:comment:7719280576876937997"),
        ("/free/tiktok/transcript", "tiktok:transcript:7698807136528207135"),
    ],
)
def test_resource_key(endpoint, key):
    assert adapt(endpoint)[0].resource_key == key


def test_a_mixed_list_round_trips_as_the_right_classes():
    items = [adapt(e)[0] for e in EXPECTED]
    ta = TypeAdapter(list[AnySourceItem])
    back = ta.validate_json(ta.dump_json(items))
    assert [type(b) for b in back] == [type(i) for i in items] and back == items


# ---------------------------------------------------------------- authors


def test_a_posts_author_has_handle_and_display_name():
    (video,) = adapt("/free/youtube/video")
    assert video.author == Author(handle="user1", display_name="user2")


def test_a_comments_plain_string_author_becomes_a_handle():
    comment = adapt("/free/youtube/comments")[0]
    assert comment.author == Author(handle="user1", display_name=None)


def test_no_author_is_none():
    out = fixture("tiktok_video") | {"author": None}
    assert adapt("/free/tiktok/video", out)[0].author is None


# ---------------------------------------------------------------- reddit


def test_reddit_post_fields():
    (post,) = adapt("/free/reddit/post")
    assert (post.title, post.subreddit, post.upvote_ratio) == ("Outdoor Basketball Shoe Recs", "BBallShoes", 1)
    assert (post.likes, post.comments) == (2, 14)
    assert post.posted_at == datetime(2026, 11, 8, 20, 33, 22, 341000, tzinfo=UTC)
    assert post.text.startswith("Hi guys") and not post.truncated


def test_reddit_search_is_full_text():
    assert not any(p.truncated for p in adapt("/free/reddit/search"))


def test_reddit_comments_drop_automoderator():
    assert all(c.author.handle != "AutoModerator" for c in adapt("/free/reddit/comments"))


def test_reddit_comment_threading():
    top, reply, other = adapt("/free/reddit/comments")
    assert (top.reply_to, top.depth) == (None, 0)
    assert (reply.reply_to, reply.depth) == (top.id, 1)
    assert other.reply_to is None
    assert {c.parent_id for c in (top, reply, other)} == {"1xr8dci"}


def test_reddit_comment_url():
    top = adapt("/free/reddit/comments")[0]
    assert top.url == "https://www.reddit.com/comments/1xr8dci/_/19scea3c9r51f/"


# ---------------------------------------------------------------- youtube


def test_youtube_search_is_truncated_and_the_video_is_not():
    assert all(v.truncated for v in adapt("/free/youtube/search"))
    (video,) = adapt("/free/youtube/video")
    assert not video.truncated and len(video.text) > 300


def test_youtube_video_fields():
    (video,) = adapt("/free/youtube/video")
    assert video.title == "Top 5 OUTDOOR Basketball Shoes"
    assert (video.channel.id, video.channel.name) == ("UC_channel_1", "user2")
    assert (video.views, video.likes, video.comments, video.duration_seconds) == (17683, 235, 82, 519)


def test_youtube_comment_url_and_parent():
    comment = adapt("/free/youtube/comments")[0]
    assert comment.parent_id == "IHByjDc0Qos"
    assert comment.url == "https://www.youtube.com/watch?v=IHByjDc0Qos&lc=UgzwL0gA2gSgb0KQDWd4AaABAg"
    assert (comment.likes, comment.replies) == (9, 7)


def test_youtube_transcript():
    (t,) = adapt("/free/youtube/transcript")
    assert (t.id, t.parent_id, t.language) == ("IHByjDc0Qos", "IHByjDc0Qos", "en")
    assert t.url == "https://www.youtube.com/watch?v=IHByjDc0Qos"
    assert len(t.segments) == 10
    assert (t.segments[0].start_ms, t.segments[0].duration_ms, t.segments[0].text) == (
        400, 2700, "Hi there. I hope you're having a good")
    assert t.text.startswith("Hi there.")


# ---------------------------------------------------------------- tiktok


def test_tiktok_video_fields():
    (video,) = adapt("/free/tiktok/video")
    assert (video.views, video.shares, video.duration_seconds, video.hashtags) == (305765, 741, 62, [])
    assert video.url == "https://www.tiktok.com/@user1/video/7698807136528207135"


def test_tiktok_comments_have_no_url():
    assert all(c.url is None for c in adapt("/free/tiktok/comments"))


def test_tiktok_transcript_has_no_language_or_url():
    (t,) = adapt("/free/tiktok/transcript")
    assert t.language is None and t.url is None and len(t.segments) == 10


# ---------------------------------------------------------------- odd inputs


def test_a_transcript_with_no_text_is_empty():
    out = fixture("youtube_transcript") | {"text": "", "segments": []}
    assert adapt("/free/youtube/transcript", out) == []


def test_an_entry_without_an_id_is_skipped():
    out = fixture("youtube_comments")
    out["comments"][1].pop("id")
    assert len(adapt("/free/youtube/comments", out)) == 2


def test_an_item_with_only_an_id_still_adapts():
    (video,) = adapt("/free/youtube/video", {"id": "abc"})
    assert isinstance(video, SourceItem)
    assert (video.title, video.author, video.channel, video.views, video.posted_at, video.text) == (
        None, None, None, None, None, "")


def test_a_bad_segment_is_skipped():
    out = fixture("youtube_transcript")
    out["segments"][0] = {"text": "no timing"}
    assert len(adapt("/free/youtube/transcript", out)[0].segments) == 9

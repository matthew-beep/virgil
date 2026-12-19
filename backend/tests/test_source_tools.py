"""The three source readers (reddit_thread, youtube_video, tiktok_video): IDs
from links, what each asks Monid for, and what the model gets back. monid_fetch
is faked with the real adapters on the spike's anonymised captures; the
pipeline itself is tested in test_source_fetch.py. See
docs/specs/research-sources.md, Milestone 2 §6."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.agents.base import MAX_RESULT_CHARS
from app.agents.web import INSTRUCTIONS, web_search_agent
from app.tools import TOOLS, run_tool
from app.tools.sources import fetch, reddit, tiktok, youtube, ytdlp
from app.tools.sources.adapters import MONID_ADAPTERS
from app.tools.sources.monid import MonidUnavailable

FIXTURES = Path(__file__).parent / "fixtures" / "monid" / "adapters"
FETCHED = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
LIFTS = datetime(2026, 12, 18, 13, 0, tzinfo=UTC)


def run(coro):
    return asyncio.run(coro)


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def size(result) -> int:
    return len(json.dumps(result, default=str))


class FakeFetch:
    """monid_fetch, answering each endpoint from its fixture unless told otherwise."""

    def __init__(self, monkeypatch, **overrides):
        # endpoint name ("reddit_comments") -> raw output, a Refused, or an exception
        self.overrides = overrides
        self.calls: list[tuple[str, dict, str | None]] = []
        # Calls running at once, and the most there ever were.
        self.in_flight = 0
        self.most_at_once = 0
        monkeypatch.setattr(fetch, "monid_fetch", self)

    async def __call__(self, endpoint, body, *, resource_key=None):
        self.calls.append((endpoint, body, resource_key))
        self.in_flight += 1
        self.most_at_once = max(self.most_at_once, self.in_flight)
        try:
            # Gives the other call a turn: if the two run together, both are
            # in flight here.
            await asyncio.sleep(0)
            return self._answer(endpoint)
        finally:
            self.in_flight -= 1

    def _answer(self, endpoint):
        name = endpoint.removeprefix("/free/").replace("/", "_")
        outcome = self.overrides.get(name, fixture(name))
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, fetch.Refused):
            return outcome
        return fetch.Fetched(MONID_ADAPTERS[endpoint](outcome, run_id="01RUN", fetched_at=FETCHED), cached=False)


REFUSED = fetch.Refused(limit="monid_hourly", resets_at=LIFTS)


class FakeYtdlp:
    """ytdlp.read: by default yt-dlp fails, so youtube_video goes on to Monid."""

    def __init__(self, monkeypatch, outcome=None):
        self.outcome = outcome if outcome is not None else ytdlp.YtdlpError("unavailable")
        self.calls: list[str] = []
        monkeypatch.setattr(ytdlp, "read", self)

    async def __call__(self, video_id):
        self.calls.append(video_id)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@pytest.fixture(autouse=True)
def ytdlp_fails(monkeypatch):
    """No test runs yt-dlp; the Monid tests below see it fail first."""
    return FakeYtdlp(monkeypatch)


def ytdlp_read(*, transcript_text=None, translated_from=None, video=True, cached=False):
    """A ytdlp.Read built from the yt-dlp fixtures."""
    yfix = Path(__file__).parent / "fixtures" / "ytdlp"
    info = json.loads((yfix / "info.json").read_text())
    caps = json.loads((yfix / "captions.json3").read_text())
    [v] = ytdlp.adapt_video(ytdlp.trim_info(info), run_id=None, fetched_at=FETCHED)
    out = ytdlp.transcript_output(v.id, ytdlp.Track("en-orig", "https://x", translated_from), "en", caps)
    if transcript_text is not None:
        out["segments"] = [{"startMs": 0, "durationMs": 1, "text": transcript_text}]
    [t] = ytdlp.adapt_transcript(out, run_id=None, fetched_at=FETCHED)
    return ytdlp.Read(v if video else None, t, cached)


# ---------------------------------------------------------------- IDs from links


@pytest.mark.parametrize(
    ("given", "post_id"),
    [
        ("https://www.reddit.com/r/BBallShoes/comments/1xr8dci/outdoor_basketball_shoe_recs/", "1xr8dci"),
        ("https://old.reddit.com/r/BBallShoes/comments/1xr8dci/", "1xr8dci"),
        ("reddit.com/comments/1xr8dci", "1xr8dci"),
        ("https://redd.it/1xr8dci", "1xr8dci"),
        ("https://www.reddit.com/r/BBallShoes/comments/1xr8dci/_/oabc123/", "1xr8dci"),
        ("1xr8dci", "1xr8dci"),
        ("t3_1xr8dci", "1xr8dci"),
        ("  1XR8DCI ", "1xr8dci"),
        ("https://www.reddit.com/u/someone/comments/1xr8dci/my_post/", "1xr8dci"),
        ("https://www.reddit.com/user/someone/comments/1xr8dci/", "1xr8dci"),
    ],
)
def test_reddit_post_id(given, post_id):
    assert reddit.post_id(given) == post_id


@pytest.mark.parametrize(
    ("given", "video_id"),
    [
        ("https://www.youtube.com/watch?v=IHByjDc0Qos", "IHByjDc0Qos"),
        ("https://www.youtube.com/watch?feature=share&v=IHByjDc0Qos&t=30s", "IHByjDc0Qos"),
        ("https://m.youtube.com/watch?v=IHByjDc0Qos", "IHByjDc0Qos"),
        ("https://youtu.be/IHByjDc0Qos?si=abc", "IHByjDc0Qos"),
        ("https://www.youtube.com/shorts/IHByjDc0Qos", "IHByjDc0Qos"),
        ("https://www.youtube.com/embed/IHByjDc0Qos", "IHByjDc0Qos"),
        ("https://www.youtube.com/live/IHByjDc0Qos", "IHByjDc0Qos"),
        ("IHByjDc0Qos", "IHByjDc0Qos"),
    ],
)
def test_youtube_video_id(given, video_id):
    assert youtube.video_id(given) == video_id


@pytest.mark.parametrize(
    ("given", "video_id"),
    [
        ("https://www.tiktok.com/@user1/video/7698807136528207135", "7698807136528207135"),
        ("https://www.tiktok.com/@user1/video/7698807136528207135?lang=en", "7698807136528207135"),
        ("7698807136528207135", "7698807136528207135"),
    ],
)
def test_tiktok_video_id(given, video_id):
    assert tiktok.video_id(given) == video_id


@pytest.mark.parametrize(
    "parse",
    [reddit.post_id, youtube.video_id, tiktok.video_id],
)
def test_a_link_that_doesnt_parse_is_none(parse):
    # Short share links (vm.tiktok.com/..., reddit.com/r/x/s/...) go to Monid as given.
    assert parse("https://vm.tiktok.com/ZMabc/") is None
    assert parse("https://www.reddit.com/r/BBallShoes/s/AbCdEf") is None
    assert parse("not a link") is None


# ---------------------------------------------------------------- reddit_thread


def test_reddit_thread_asks_for_the_post_and_its_comments(monkeypatch):
    fake = FakeFetch(monkeypatch)
    run(reddit.reddit_thread("https://www.reddit.com/r/BBallShoes/comments/1xr8dci/outdoor_basketball_shoe_recs/"))
    assert fake.calls == [
        ("/free/reddit/post", {"post": "1xr8dci"}, "reddit:post:1xr8dci"),
        ("/free/reddit/comments", {"post": "1xr8dci", "limit": 25}, None),
    ]


@pytest.mark.parametrize(
    "read",
    [
        lambda: reddit.reddit_thread("1xr8dci"),
        lambda: youtube.youtube_video("IHByjDc0Qos"),
        lambda: tiktok.tiktok_video("7698807136528207135"),
    ],
)
def test_a_readers_two_calls_run_at_the_same_time(monkeypatch, read):
    fake = FakeFetch(monkeypatch)
    run(read())
    assert len(fake.calls) == 2 and fake.most_at_once == 2


def test_reddit_thread_sends_a_link_it_cant_parse_as_given(monkeypatch):
    fake = FakeFetch(monkeypatch)
    run(reddit.reddit_thread("https://www.reddit.com/r/BBallShoes/s/AbCdEf"))
    assert fake.calls[0] == ("/free/reddit/post", {"post": "https://www.reddit.com/r/BBallShoes/s/AbCdEf"}, None)


def test_reddit_thread_result(monkeypatch):
    FakeFetch(monkeypatch)
    out = run(reddit.reddit_thread("1xr8dci"))

    assert out["url"] == "https://www.reddit.com/r/BBallShoes/comments/1xr8dci/outdoor_basketball_shoe_recs/"
    assert out["title"] == "Outdoor Basketball Shoe Recs"
    assert out["date"] == "2026-11-08"
    assert out["subreddit"] == "BBallShoes" and out["author"] == "user1"
    assert out["likes"] == 2 and out["upvote_ratio"] == 1 and out["comment_count"] == 14
    assert out["text"].startswith("Hi guys")
    assert out["provider"] == "monid"
    # AutoModerator is dropped by the adapter: three people's comments.
    assert len(out["comments"]) == 3 and out["total_comments"] == 3 and out["start"] == 0
    first, reply = out["comments"][0], out["comments"][1]
    assert set(first) == {"author", "text", "likes", "depth", "date"}
    assert first["depth"] == 0 and reply["depth"] == 1
    assert "more" not in out
    assert "run_id" not in json.dumps(out) and "fetched_at" not in json.dumps(out)


def test_a_post_monid_cut_short_says_so(monkeypatch):
    post = {**fixture("reddit_post"), "text": "y" * 999 + "…"}
    FakeFetch(monkeypatch, reddit_post=post)
    out = run(reddit.reddit_thread("1xr8dci"))
    assert "first 1,000 characters" in out["text_cut"]
    assert "fetch_page" in out["text_cut"]


def test_a_whole_post_has_no_cut_note(monkeypatch):
    FakeFetch(monkeypatch)
    assert "text_cut" not in run(reddit.reddit_thread("1xr8dci"))


def test_reddit_thread_cites_the_post(monkeypatch):
    FakeFetch(monkeypatch)
    out = run(reddit.reddit_thread("1xr8dci"))
    assert TOOLS["reddit_thread"].citation(out) == {"url": out["url"], "title": out["title"], "date": "2026-11-08"}


def test_a_long_thread_comes_in_parts(monkeypatch):
    raw = fixture("reddit_comments")
    raw["comments"] = [
        {**raw["comments"][1], "id": f"c{i}", "text": f"comment {i} " + "y" * 980} for i in range(25)
    ]
    fake = FakeFetch(monkeypatch, reddit_comments=raw)
    first = run(reddit.reddit_thread("1xr8dci"))
    assert size(first) <= fetch.RESULT_MAX_CHARS
    assert "more" in first and first["total_comments"] == 25
    start = int(first["more"].rsplit("start=", 1)[1])

    nxt = run(reddit.reddit_thread("1xr8dci", start=start))
    assert size(nxt) <= fetch.RESULT_MAX_CHARS
    assert nxt["start"] == start and nxt["comments"][0]["text"].startswith(f"comment {start} ")
    # Later parts skip the post body, but keep what the citation needs.
    assert "text" not in nxt and nxt["url"] == first["url"] and nxt["title"] == first["title"]
    # The same two calls again: both answered from the cache.
    assert fake.calls[2:] == fake.calls[:2]


def test_reddit_thread_with_no_comments(monkeypatch):
    FakeFetch(monkeypatch, reddit_comments=None)
    out = run(reddit.reddit_thread("1xr8dci"))
    assert out["comments"] == [] and out["note"] == "No comments."


def test_reddit_thread_keeps_the_post_when_comments_are_refused(monkeypatch):
    FakeFetch(monkeypatch, reddit_comments=REFUSED)
    out = run(reddit.reddit_thread("1xr8dci"))
    assert out["title"] == "Outdoor Basketball Shoe Recs" and out["comments"] == []
    assert "quota" in out["note"] and LIFTS.isoformat() in out["note"]


def test_reddit_thread_keeps_the_post_when_comments_fail(monkeypatch):
    FakeFetch(monkeypatch, reddit_comments=MonidUnavailable("couldn't reach Monid"))
    out = run(reddit.reddit_thread("1xr8dci"))
    assert out["comments"] == [] and "couldn't reach Monid" in out["note"]


@pytest.mark.parametrize("filler", ["x", "😀"])
def test_a_long_post_and_comment_still_fit(monkeypatch, filler):
    post = {**fixture("reddit_post"), "text": filler * 20000}
    comments = fixture("reddit_comments")
    comments["comments"] = [{**comments["comments"][1], "text": filler * 20000}] * 8
    FakeFetch(monkeypatch, reddit_post=post, reddit_comments=comments)
    out = run(reddit.reddit_thread("1xr8dci"))
    assert size({"cite_as": 1, **out}) <= MAX_RESULT_CHARS
    assert out["text"].endswith("…") and out["comments"][0]["text"].endswith("…")
    assert "more" in out  # the way to the rest survives


def test_a_later_part_keeps_the_note_when_comments_are_refused(monkeypatch):
    FakeFetch(monkeypatch, reddit_comments=REFUSED)
    out = run(reddit.reddit_thread("1xr8dci", start=5))
    assert out["comments"] == [] and "quota" in out["note"]


def test_reddit_thread_refused_up_front(monkeypatch):
    fake = FakeFetch(monkeypatch, reddit_post=REFUSED)
    out = run(reddit.reddit_thread("1xr8dci"))
    assert out == REFUSED.content()
    assert len(fake.calls) == 2  # both asked at once
    assert TOOLS["reddit_thread"].citation(out) is None


def test_reddit_thread_on_a_missing_post_fails(monkeypatch):
    fake = FakeFetch(monkeypatch, reddit_post=None)
    result = run(run_tool(TOOLS["reddit_thread"], {"post": "zzzzzz"}))
    assert not result.ok and "No Reddit post" in result.error
    assert len(fake.calls) == 2  # both asked at once; a missing post's comments answer empty


# ---------------------------------------------------------------- youtube_video


def test_youtube_video_asks_for_the_video_and_its_transcript(monkeypatch):
    fake = FakeFetch(monkeypatch)
    run(youtube.youtube_video("https://youtu.be/IHByjDc0Qos"))
    assert fake.calls == [
        ("/free/youtube/video", {"video": "IHByjDc0Qos"}, "youtube:video:IHByjDc0Qos"),
        ("/free/youtube/transcript", {"video": "IHByjDc0Qos"}, "youtube:transcript:IHByjDc0Qos"),
    ]


def test_youtube_video_result(monkeypatch):
    FakeFetch(monkeypatch)
    out = run(youtube.youtube_video("IHByjDc0Qos"))

    assert out["url"] == "https://www.youtube.com/watch?v=IHByjDc0Qos"
    assert out["title"] == "Top 5 OUTDOOR Basketball Shoes" and out["date"] == "2026-11-18"
    assert out["channel"] == "user2" and out["views"] == 17683 and out["likes"] == 235
    assert out["comment_count"] == 82 and out["duration_seconds"] == 519
    assert out["description"] and out["provider"] == "monid"
    assert out["transcript"] == fixture("youtube_transcript")["text"]
    assert out["start"] == 0 and "more" not in out
    assert "segments" not in json.dumps(out) and "thumb" not in json.dumps(out)
    assert TOOLS["youtube_video"].citation(out) == {"url": out["url"], "title": out["title"], "date": "2026-11-18"}


def test_a_long_transcript_comes_in_parts(monkeypatch):
    raw = fixture("youtube_transcript")
    raw["text"] = " ".join(f"sentence {i} about shoes." for i in range(2000))
    FakeFetch(monkeypatch, youtube_transcript=raw)
    first = run(youtube.youtube_video("IHByjDc0Qos"))
    assert size(first) <= fetch.RESULT_MAX_CHARS and "more" in first
    start = int(first["more"].rsplit("start=", 1)[1])

    nxt = run(youtube.youtube_video("IHByjDc0Qos", start=start))
    assert size(nxt) <= fetch.RESULT_MAX_CHARS
    assert first["transcript"] + nxt["transcript"] == raw["text"][: start + len(nxt["transcript"])]
    assert "description" not in nxt and nxt["url"] == first["url"] and nxt["title"] == first["title"]


def test_an_emoji_description_still_fits(monkeypatch):
    raw = {**fixture("youtube_video"), "text": "🏀" * 5000}
    FakeFetch(monkeypatch, youtube_video=raw)
    out = run(youtube.youtube_video("IHByjDc0Qos"))
    assert size({"cite_as": 1, **out}) <= MAX_RESULT_CHARS


def test_youtube_video_without_captions(monkeypatch):
    FakeFetch(monkeypatch, youtube_transcript=None)
    out = run(youtube.youtube_video("IHByjDc0Qos"))
    assert out["transcript"] is None and "captions" in out["note"]
    assert out["title"] and out["description"]


def test_youtube_video_keeps_the_video_when_the_transcript_is_refused(monkeypatch):
    FakeFetch(monkeypatch, youtube_transcript=REFUSED)
    out = run(youtube.youtube_video("IHByjDc0Qos"))
    assert out["title"] and out["transcript"] is None and LIFTS.isoformat() in out["note"]


def test_youtube_video_refused_up_front(monkeypatch):
    fake = FakeFetch(monkeypatch, youtube_video=REFUSED)
    assert run(youtube.youtube_video("IHByjDc0Qos")) == REFUSED.content()
    assert len(fake.calls) == 2


def test_youtube_video_on_a_missing_video_fails(monkeypatch):
    FakeFetch(monkeypatch, youtube_video=None)
    result = run(run_tool(TOOLS["youtube_video"], {"video": "AAAAAAAAAAA"}))
    assert not result.ok and "No YouTube video" in result.error


# ---------------------------------------------------------------- youtube_video through yt-dlp


def test_youtube_video_reads_with_ytdlp_first_and_spends_no_monid(monkeypatch):
    FakeYtdlp(monkeypatch, ytdlp_read())
    fake = FakeFetch(monkeypatch)
    out = run(youtube.youtube_video("https://youtu.be/0Zt3LLgq_2Y"))
    assert fake.calls == []
    assert out["provider"] == "ytdlp"
    assert out["url"] == "https://www.youtube.com/watch?v=0Zt3LLgq_2Y"
    assert out["title"] == "Top 10 Best Basketball Shoes of 2026" and out["channel"] == "user2"
    assert out["date"] == "2026-12-05" and out["duration_seconds"] == 769
    assert out["transcript"].startswith("If you think the best basketball shoe")
    assert out["description"].startswith("Number 10.")
    assert TOOLS["youtube_video"].citation(out)["url"] == out["url"]


def test_ytdlp_gets_the_parsed_id(monkeypatch):
    fake = FakeYtdlp(monkeypatch, ytdlp_read())
    FakeFetch(monkeypatch)
    run(youtube.youtube_video("https://www.youtube.com/watch?v=0Zt3LLgq_2Y&t=30s"))
    assert fake.calls == ["0Zt3LLgq_2Y"]


def test_a_link_that_doesnt_parse_skips_ytdlp(monkeypatch):
    fake = FakeYtdlp(monkeypatch, ytdlp_read())
    monid = FakeFetch(monkeypatch)
    run(youtube.youtube_video("https://www.youtube.com/@somechannel/featured"))
    assert fake.calls == [] and monid.calls


@pytest.mark.parametrize("kind", ["error", "blocked"])
def test_when_ytdlp_fails_monid_answers(monkeypatch, kind):
    FakeYtdlp(monkeypatch, ytdlp.YtdlpError("nope", kind=kind))
    fake = FakeFetch(monkeypatch)
    out = run(youtube.youtube_video("IHByjDc0Qos"))
    assert out["provider"] == "monid" and len(fake.calls) == 2


def test_a_video_ytdlp_says_is_missing_fails_without_monid(monkeypatch):
    FakeYtdlp(monkeypatch, ytdlp_read(video=False))
    fake = FakeFetch(monkeypatch)
    result = run(run_tool(TOOLS["youtube_video"], {"video": "AAAAAAAAAAA"}))
    assert not result.ok and "No YouTube video" in result.error
    assert fake.calls == []


def test_no_captions_from_ytdlp_doesnt_ask_monid(monkeypatch):
    read = ytdlp_read()
    FakeYtdlp(monkeypatch, ytdlp.Read(read.video, None, False))
    fake = FakeFetch(monkeypatch)
    out = run(youtube.youtube_video("0Zt3LLgq_2Y"))
    assert out["transcript"] is None and "captions" in out["note"] and fake.calls == []


def test_a_translated_transcript_is_marked(monkeypatch):
    FakeYtdlp(monkeypatch, ytdlp_read(translated_from="ja"))
    FakeFetch(monkeypatch)
    out = run(youtube.youtube_video("0Zt3LLgq_2Y"))
    assert out["translated_from"] == "ja"
    assert "machine translation" in out["translation_note"]


def test_a_long_ytdlp_transcript_comes_in_parts(monkeypatch):
    FakeYtdlp(monkeypatch, ytdlp_read(transcript_text=" ".join(f"sentence {i} about shoes." for i in range(2000))))
    FakeFetch(monkeypatch)
    first = run(youtube.youtube_video("0Zt3LLgq_2Y"))
    assert size({"cite_as": 1, **first}) <= MAX_RESULT_CHARS and "more" in first
    start = int(first["more"].rsplit("start=", 1)[1])
    nxt = run(youtube.youtube_video("0Zt3LLgq_2Y", start=start))
    assert nxt["start"] == start and "description" not in nxt and nxt["provider"] == "ytdlp"


# ---------------------------------------------------------------- tiktok_video


def test_tiktok_video_asks_for_the_video_and_its_transcript(monkeypatch):
    fake = FakeFetch(monkeypatch)
    run(tiktok.tiktok_video("https://www.tiktok.com/@user1/video/7698807136528207135"))
    assert fake.calls == [
        ("/free/tiktok/video", {"video": "7698807136528207135"}, "tiktok:video:7698807136528207135"),
        ("/free/tiktok/transcript", {"video": "7698807136528207135"}, "tiktok:transcript:7698807136528207135"),
    ]


def test_tiktok_video_result(monkeypatch):
    FakeFetch(monkeypatch)
    out = run(tiktok.tiktok_video("7698807136528207135"))

    assert out["url"] == "https://www.tiktok.com/@user1/video/7698807136528207135"
    # TikTok has no titles: the caption stands in.
    assert out["title"] == "Durable basketball shoes" and out["caption"] == "Durable basketball shoes"
    assert out["author"] == "user1" and out["date"] == "2026-10-20"
    assert out["views"] == 305765 and out["shares"] == 741 and out["duration_seconds"] == 62
    assert out["transcript"] == fixture("tiktok_transcript")["text"]
    assert TOOLS["tiktok_video"].citation(out)["url"] == out["url"]


def test_a_tiktok_with_no_caption_is_titled_by_its_author(monkeypatch):
    raw = {**fixture("tiktok_video"), "text": ""}
    FakeFetch(monkeypatch, tiktok_video=raw)
    out = run(tiktok.tiktok_video("7698807136528207135"))
    assert out["title"] == "TikTok by @user1"


def test_a_tiktok_with_no_caption_or_author(monkeypatch):
    raw = {**fixture("tiktok_video"), "text": "", "author": None}
    FakeFetch(monkeypatch, tiktok_video=raw)
    out = run(tiktok.tiktok_video("7698807136528207135"))
    assert out["title"] == "TikTok video" and "None" not in out["title"]


def test_a_huge_caption_still_leaves_room_for_the_transcript(monkeypatch):
    raw = {**fixture("tiktok_video"), "text": "🏀" * 4000, "hashtags": [f"tag{i}" for i in range(200)]}
    FakeFetch(monkeypatch, tiktok_video=raw)
    out = run(tiktok.tiktok_video("7698807136528207135"))
    assert size({"cite_as": 1, **out}) <= MAX_RESULT_CHARS
    assert len(out["hashtags"]) == tiktok.HASHTAGS_MAX
    assert out["transcript"] == fixture("tiktok_transcript")["text"]


def test_tiktok_video_without_speech(monkeypatch):
    FakeFetch(monkeypatch, tiktok_transcript=None)
    out = run(tiktok.tiktok_video("7698807136528207135"))
    assert out["transcript"] is None and "speech" in out["note"]


# ---------------------------------------------------------------- registration


def test_the_readers_are_registered_read_only_web_tools():
    for name in ("reddit_thread", "youtube_video", "tiktok_video"):
        tool = TOOLS[name]
        assert tool.mutating is False and tool.provenance == "web" and tool.citation is not None
        assert "start" in tool.args_schema["properties"]


def test_every_reader_result_fits_the_loops_cap(monkeypatch):
    FakeFetch(monkeypatch)
    for out in (
        run(reddit.reddit_thread("1xr8dci")),
        run(youtube.youtube_video("IHByjDc0Qos")),
        run(tiktok.tiktok_video("7698807136528207135")),
    ):
        assert size({"cite_as": 1, **out}) <= MAX_RESULT_CHARS


def test_the_web_agent_reads_social_links_with_the_readers():
    names = [t.name for t in web_search_agent.tools]
    assert names == ["web_search", "fetch_page", "reddit_thread", "youtube_video", "tiktok_video"]
    assert web_search_agent.max_steps == 8
    assert "reddit_thread" in INSTRUCTIONS and "instead of fetch_page" in INSTRUCTIONS
    assert "Reddit" in web_search_agent.description


def test_the_web_agent_has_room_for_findings_and_is_told_to_keep_them_short():
    assert web_search_agent.max_tokens == 2048
    assert "300 words" in INSTRUCTIONS and "No headings" in INSTRUCTIONS
    # fetch_page can't read these sites, so the agent shouldn't fall back to it.
    assert "fetch_page can't read Reddit" in INSTRUCTIONS

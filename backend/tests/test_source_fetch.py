"""monid_fetch, the pipeline every source tool goes through (cache, gate, client,
ledger, adapter), and the helpers that keep a result in parts. Cache, gate,
client and ledger are fakes: no database, no network. See
app/tools/sources/fetch.py and docs/specs/research-sources.md, Milestone 2 §6."""

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app import budget, fetch_cache, provider_calls, request_context
from app.agents.base import MAX_RESULT_CHARS
from app.budget import Decision
from app.fetch_cache import Cached
from app.tools.sources import fetch, monid
from app.tools.sources.items import RedditPost
from app.tools.sources.monid import (
    BudgetBlocked,
    MonidUnavailable,
    ProviderError,
    RateLimited,
    RunResult,
)

FIXTURES = Path(__file__).parent / "fixtures" / "monid" / "adapters"
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
POST = "/free/reddit/post"
BODY = {"post": "1xr8dci"}


def run(coro):
    return asyncio.run(coro)


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def answer(output, *, empty=False, run_id="01RUN", count=1) -> RunResult:
    return RunResult(
        output=output, empty=empty, run_id=run_id, provider_http_status=404 if empty else 200,
        cost_micro_usd=0, result_count=0 if empty else count, latency_ms=3000,
    )


class FakeClient:
    def __init__(self, outcomes):
        # endpoint -> RunResult or MonidError to raise
        self.outcomes = outcomes
        self.calls = []

    async def run(self, provider, endpoint, input, **kw):
        self.calls.append({"provider": provider, "endpoint": endpoint, "input": input, **kw})
        outcome = self.outcomes[endpoint]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class Fakes:
    """Stands in for the cache, the gate, the client and the ledger."""

    def __init__(self, monkeypatch, *, client=None, decision=budget.ALLOWED, cached=None):
        self.client = client
        self.decision = decision
        self.cached = dict(cached or {})  # (endpoint, hash) -> Cached
        self.rows: list[dict] = []
        self.puts: list[dict] = []
        self.gate_checks = 0
        monkeypatch.setattr(provider_calls, "record", self._record)
        monkeypatch.setattr(fetch_cache, "get", self._get)
        monkeypatch.setattr(fetch_cache, "put", self._put)
        monkeypatch.setattr(budget, "check_monid", self._check)
        monkeypatch.setattr(monid, "get_client", lambda: self.client)
        monkeypatch.setattr(fetch, "_now", lambda: NOW)

    async def _record(self, **kw):
        self.rows.append(kw)

    async def _get(self, provider, endpoint, input_hash):
        return self.cached.get((endpoint, input_hash))

    async def _put(self, provider, endpoint, input_hash, **kw):
        self.puts.append({"provider": provider, "endpoint": endpoint, "input_hash": input_hash, **kw})

    async def _check(self):
        self.gate_checks += 1
        return self.decision


def hash_of(endpoint=POST, body=BODY):
    return provider_calls.input_hash("monid", endpoint, {"body": body})


def cached_post(empty=False):
    return Cached(
        provider="monid", endpoint=POST, output=None if empty else fixture("reddit_post"), empty=empty,
        external_id="01OLD", fetched_at=NOW - timedelta(days=1),
    )


# ---------------------------------------------------------------- cache hit


def test_a_cache_hit_makes_no_call_and_writes_one_row(monkeypatch):
    fakes = Fakes(monkeypatch, client=FakeClient({}), cached={(POST, hash_of()): cached_post()})
    got = run(fetch.monid_fetch(POST, BODY, resource_key="reddit:post:1xr8dci"))

    assert isinstance(got, fetch.Fetched) and got.cached
    assert [type(i) for i in got.items] == [RedditPost]
    assert got.items[0].run_id == "01OLD"
    assert got.items[0].fetched_at == NOW - timedelta(days=1)
    assert fakes.client.calls == [] and fakes.puts == [] and fakes.gate_checks == 0
    [row] = fakes.rows
    assert row["cache_hit"] is True and row["status"] == "ok"
    assert row["provider"] == "monid" and row["endpoint"] == POST and row["input_hash"] == hash_of()
    assert row["cost_micro_usd"] == 0 and row["external_id"] == "01OLD"


def test_a_cached_empty_answer_is_a_hit_with_no_items(monkeypatch):
    fakes = Fakes(monkeypatch, client=FakeClient({}), cached={(POST, hash_of()): cached_post(empty=True)})
    got = run(fetch.monid_fetch(POST, BODY))

    assert got.items == [] and got.cached
    assert fakes.rows[0]["status"] == "empty" and fakes.rows[0]["cache_hit"] is True


# ---------------------------------------------------------------- the gate


def test_a_refusal_from_the_gate_makes_no_call(monkeypatch):
    lifts = NOW + timedelta(minutes=20)
    refused = Decision(False, "monid_hourly", 45, 45, lifts)
    fakes = Fakes(monkeypatch, client=FakeClient({}), decision=refused)
    got = run(fetch.monid_fetch(POST, BODY))

    assert got == fetch.Refused(limit="monid_hourly", resets_at=lifts)
    assert fakes.client.calls == [] and fakes.puts == []
    [row] = fakes.rows
    assert row["status"] == "quota_exhausted" and row["cache_hit"] is False


def test_a_refusal_reads_as_a_status_not_an_error():
    lifts = NOW + timedelta(minutes=20)
    content = fetch.Refused(limit="monid_daily", resets_at=lifts).content()
    assert content["status"] == "quota_exhausted"
    assert content["limit"] == "monid_daily"
    assert content["resets_at"] == lifts.isoformat()
    assert "url" not in content  # nothing to cite


# ---------------------------------------------------------------- a call


def test_a_miss_calls_monid_once_caches_and_writes_one_row(monkeypatch):
    client = FakeClient({POST: answer(fixture("reddit_post"))})
    fakes = Fakes(monkeypatch, client=client)
    got = run(fetch.monid_fetch(POST, BODY, resource_key="reddit:post:1xr8dci"))

    assert not got.cached and got.items[0].id == "1xr8dci"
    assert got.items[0].run_id == "01RUN" and got.items[0].fetched_at == NOW
    [call] = client.calls
    assert call["provider"] == "sft" and call["endpoint"] == POST
    assert call["input"] == {"body": BODY}
    assert call["max_cost"] == 0
    [put] = fakes.puts
    assert put["input_hash"] == hash_of() and put["output"] == fixture("reddit_post")
    assert put["empty"] is False and put["resource_key"] == "reddit:post:1xr8dci" and put["external_id"] == "01RUN"
    [row] = fakes.rows
    assert row["status"] == "ok" and row["cache_hit"] is False and row["external_id"] == "01RUN"
    assert row["input_hash"] == hash_of() and row["latency_ms"] >= 0


def test_an_empty_answer_is_cached_as_empty(monkeypatch):
    fakes = Fakes(monkeypatch, client=FakeClient({POST: answer(None, empty=True)}))
    got = run(fetch.monid_fetch(POST, BODY))

    assert got.items == []
    assert fakes.puts[0]["empty"] is True
    assert fakes.rows[0]["status"] == "empty"


def test_no_key_fails_before_the_gate(monkeypatch):
    fakes = Fakes(monkeypatch, client=None)
    with pytest.raises(fetch.SourceError, match="MONID_API_KEY"):
        run(fetch.monid_fetch(POST, BODY))
    assert fakes.gate_checks == 0 and fakes.rows == [] and fakes.puts == []


def test_an_answer_the_adapter_cant_read_is_an_error_and_not_cached(monkeypatch):
    def unreadable(output, *, run_id, fetched_at):
        raise KeyError("id")

    monkeypatch.setitem(fetch.MONID_ADAPTERS, POST, unreadable)
    fakes = Fakes(monkeypatch, client=FakeClient({POST: answer({"odd": "shape"})}))
    with pytest.raises(fetch.SourceError, match="couldn't be read"):
        run(fetch.monid_fetch(POST, BODY))

    assert fakes.puts == []  # the next call asks Monid again
    [row] = fakes.rows
    assert row["status"] == "error" and row["cache_hit"] is False
    assert row["external_id"] == "01RUN" and "KeyError" in row["error"]


def test_the_tag_is_the_job_or_chat(monkeypatch):
    client = FakeClient({POST: answer(fixture("reddit_post"))})
    Fakes(monkeypatch, client=client)
    run(fetch.monid_fetch(POST, BODY))
    assert client.calls[0]["tag"] == "chat"

    async def in_job():
        request_context.job_id.set("0193f0aa-0000-7000-8000-000000000001")
        await fetch.monid_fetch(POST, BODY)

    run(in_job())
    assert client.calls[1]["tag"] == "0193f0aa-0000-7000-8000-000000000001"


def test_the_idempotency_key_is_the_call_and_the_utc_day(monkeypatch):
    client = FakeClient({POST: answer(fixture("reddit_post"))})
    Fakes(monkeypatch, client=client)
    run(fetch.monid_fetch(POST, BODY))
    monkeypatch.setattr(fetch, "_now", lambda: NOW + timedelta(days=1))
    run(fetch.monid_fetch(POST, BODY))

    today, tomorrow = (c["idempotency_key"] for c in client.calls)
    assert today == hashlib.sha256(f"{hash_of()}:2026-12-18".encode()).hexdigest()
    assert today != tomorrow


def test_no_api_key_says_the_sources_arent_set_up(monkeypatch):
    fakes = Fakes(monkeypatch, client=None)
    with pytest.raises(fetch.SourceError, match="MONID_API_KEY"):
        run(fetch.monid_fetch(POST, BODY))
    assert fakes.rows == []


# ---------------------------------------------------------------- Monid errors


def test_monids_429_is_a_refusal_with_its_retry_time(monkeypatch):
    fakes = Fakes(monkeypatch, client=FakeClient({POST: RateLimited("rate limited", retry_after=120)}))
    got = run(fetch.monid_fetch(POST, BODY))

    assert got == fetch.Refused(limit="monid_rate_limit", resets_at=NOW + timedelta(seconds=120))
    assert fakes.rows[0]["status"] == "rate_limited" and fakes.puts == []


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ProviderError("provider answered 503", run_id="01X", provider_http_status=503), "error"),
        (MonidUnavailable("couldn't reach Monid"), "error"),
        (BudgetBlocked("blocked: run cap", reason="run cap"), "blocked"),
    ],
)
def test_other_errors_are_recorded_then_raised(monkeypatch, error, status):
    fakes = Fakes(monkeypatch, client=FakeClient({POST: error}))
    with pytest.raises(type(error)):
        run(fetch.monid_fetch(POST, BODY))
    [row] = fakes.rows
    assert row["status"] == status and row["error"] == str(error) and row["cache_hit"] is False
    assert fakes.puts == []


# ---------------------------------------------------------------- parts


def size(result) -> int:
    return len(json.dumps(result, default=str))


def test_a_short_text_comes_whole():
    out = fetch.text_part({"url": "u"}, "transcript", "short text", 0, "transcript")
    assert out == {"url": "u", "transcript": "short text", "start": 0, "total_chars": 10}


def test_a_long_text_comes_in_parts_that_join_back_up():
    text = " ".join(f"word{i}." for i in range(5000))
    parts, start = [], 0
    while True:
        out = fetch.text_part({"url": "u"}, "transcript", text, start, "transcript")
        assert size(out) <= fetch.RESULT_MAX_CHARS
        parts.append(out["transcript"])
        if "more" not in out:
            break
        start = int(out["more"].rsplit("start=", 1)[1])
        assert out["more"].startswith(f"{len(text) - start} more characters of the transcript")
    assert "".join(parts) == text
    assert len(parts) > 2
    assert all(p.endswith(" ") for p in parts[:-1])  # cut between words


def test_a_text_part_fits_even_when_json_escapes_it():
    text = "🏀" * 20000  # each one is 12 characters of JSON
    out = fetch.text_part({"url": "u"}, "transcript", text, 0, "transcript")
    assert size(out) <= fetch.RESULT_MAX_CHARS
    assert out["transcript"] and "more" in out


def test_a_start_past_the_end_is_an_error():
    with pytest.raises(fetch.SourceError, match="past the end"):
        fetch.text_part({}, "transcript", "abc", 3, "transcript")


def test_items_come_in_parts_that_fit():
    comments = [{"author": f"user{i}", "text": "x" * 900, "likes": i} for i in range(25)]
    seen, start = [], 0
    while True:
        out = fetch.items_part({"url": "u", "title": "t"}, "comments", comments, start, "comments")
        assert size(out) <= fetch.RESULT_MAX_CHARS
        assert out["start"] == start and out["total_comments"] == 25
        seen += out["comments"]
        if "more" not in out:
            break
        start = int(out["more"].rsplit("start=", 1)[1])
        assert out["more"].startswith(f"{25 - start} more comment")
    assert seen == comments


def test_no_items_is_an_empty_part():
    out = fetch.items_part({"url": "u"}, "comments", [], 0, "comments")
    assert out == {"url": "u", "comments": [], "start": 0, "total_comments": 0}


def test_an_item_start_past_the_end_is_an_error():
    with pytest.raises(fetch.SourceError, match="past the end"):
        fetch.items_part({}, "comments", [{"a": 1}], 1, "comments")


def test_parts_leave_room_for_the_loops_cite_as():
    assert fetch.RESULT_MAX_CHARS + len('"cite_as": 99, ') < MAX_RESULT_CHARS


def test_fit_shortens_one_field_until_the_json_fits():
    out = {"title": "t", "text": "😀" * 1000}  # 12 characters of JSON each
    fetch.fit(out, "text", 500)
    assert fetch.size(out) <= 500 and out["text"].endswith("…") and out["title"] == "t"
    small = {"text": "short"}
    assert fetch.fit(small, "text", 500) == {"text": "short"}


def test_clip_and_day():
    assert fetch.clip("abc", 5) == "abc"
    assert fetch.clip("abcdefgh", 5) == "abcd…"
    assert fetch.day(datetime(2026, 11, 2, 23, 0, tzinfo=UTC)) == "2026-11-02"
    assert fetch.day(None) is None


def test_one_item_left_is_singular():
    comments = [{"text": "x" * 4000}, {"text": "y" * 4000}, {"text": "z" * 1000}]
    out = fetch.items_part({}, "comments", comments, 0, "comments")
    assert out["more"].startswith("1 more comment:")

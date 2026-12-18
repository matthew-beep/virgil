"""The fetch cache: how long each operation is kept, what counts as fresh, and
what a read or write asks of the table. The table is a fake session: no
database. See app/fetch_cache.py and docs/specs/research-sources.md,
Milestone 2 §3."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.dialects import postgresql

from app import fetch_cache
from app.models import FetchCache

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
KEY = ("monid", "/free/reddit/post", "h" * 64)


def run(coro):
    return asyncio.run(coro)


def row(**kw) -> FetchCache:
    fields = dict(
        provider="monid", endpoint="/free/reddit/post", input_hash="h" * 64,
        resource_key="reddit:post:abc123", output={"id": "abc123"}, empty=False,
        external_id="01M9", fetched_at=NOW - timedelta(hours=1), expires_at=NOW + timedelta(days=6),
    )
    return FetchCache(**{**fields, **kw})


# ---------------------------------------------------------------- TTLs


@pytest.mark.parametrize(
    ("endpoint", "ttl"),
    [
        ("/free/reddit/search", timedelta(hours=24)),
        ("/free/tiktok/search", timedelta(hours=24)),
        ("/free/youtube/search", timedelta(hours=24)),
        ("/free/reddit/post", timedelta(days=7)),
        ("/free/reddit/comments", timedelta(days=7)),
        ("/free/tiktok/comments", timedelta(days=7)),
        ("/free/tiktok/video", timedelta(days=7)),
        ("/free/youtube/video", timedelta(days=7)),
        ("/free/youtube/comments", timedelta(days=7)),
        ("/free/tiktok/transcript", timedelta(days=30)),
        ("/free/youtube/transcript", timedelta(days=30)),
        ("transcript", timedelta(days=30)),  # a non-Monid fetcher's operation
    ],
)
def test_ttl_by_operation(endpoint, ttl):
    assert fetch_cache.ttl_for(endpoint) == ttl


def test_ttl_refuses_an_operation_it_doesnt_know():
    # A new endpoint must be given a TTL on purpose, not fall into a default.
    with pytest.raises(ValueError):
        fetch_cache.ttl_for("/free/reddit/user")


# ---------------------------------------------------------------- freshness


def test_fresh_until_it_expires():
    assert fetch_cache.is_fresh(row(expires_at=NOW + timedelta(seconds=1)), NOW)
    assert not fetch_cache.is_fresh(row(expires_at=NOW), NOW)
    assert not fetch_cache.is_fresh(row(expires_at=NOW - timedelta(days=1)), NOW)


# ---------------------------------------------------------------- fake table


class FakeSession:
    """Rows by primary key; records statements it's asked to run."""

    def __init__(self, rows: list[FetchCache] | None = None) -> None:
        self.rows = {(r.provider, r.endpoint, r.input_hash): r for r in rows or []}
        self.executed: list = []
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        assert model is FetchCache
        return self.rows.get(tuple(key))

    async def scalars(self, stmt):
        # Only by_resource selects; it filters by resource_key in SQL, so do the same.
        want = stmt.compile(dialect=postgresql.dialect()).params["resource_key_1"]
        return [r for r in self.rows.values() if r.resource_key == want]

    async def execute(self, stmt):
        self.executed.append(stmt)

    async def commit(self):
        self.committed = True


@pytest.fixture
def table(monkeypatch):
    def install(rows=None):
        session = FakeSession(rows)
        monkeypatch.setattr(fetch_cache, "get_sessionmaker", lambda: lambda: session)
        monkeypatch.setattr(fetch_cache, "_now", lambda: NOW)
        return session

    return install


# ---------------------------------------------------------------- get


def test_get_a_fresh_row(table):
    table([row()])
    hit = run(fetch_cache.get(*KEY))
    assert hit is not None
    assert (hit.provider, hit.endpoint, hit.output, hit.empty, hit.external_id) == (
        "monid", "/free/reddit/post", {"id": "abc123"}, False, "01M9")


def test_get_a_cached_empty_result(table):
    # An empty answer is cached too: a deleted post isn't fetched again.
    table([row(output=None, empty=True)])
    hit = run(fetch_cache.get(*KEY))
    assert hit is not None and hit.empty and hit.output is None


def test_get_misses_when_absent(table):
    table()
    assert run(fetch_cache.get(*KEY)) is None


def test_get_misses_when_expired(table):
    table([row(expires_at=NOW - timedelta(minutes=1))])
    assert run(fetch_cache.get(*KEY)) is None


@pytest.mark.parametrize(
    "key",
    [
        ("ytdlp", "/free/reddit/post", "h" * 64),  # same input, another provider
        ("monid", "/free/reddit/comments", "h" * 64),  # same input, another endpoint
        ("monid", "/free/reddit/post", "g" * 64),  # another input
    ],
)
def test_get_matches_the_whole_key(table, key):
    table([row()])
    assert run(fetch_cache.get(*key)) is None


# ---------------------------------------------------------------- by resource


def test_by_resource_finds_any_providers_fresh_copy(table):
    table([row(provider="ytdlp", endpoint="transcript", input_hash="y" * 64, resource_key="youtube:transcript:v1")])
    hit = run(fetch_cache.by_resource("youtube:transcript:v1"))
    # The caller needs provider and endpoint to pick the adapter.
    assert hit is not None and (hit.provider, hit.endpoint) == ("ytdlp", "transcript")


def test_by_resource_prefers_the_newest_fresh_copy(table):
    table([
        row(provider="monid", input_hash="a" * 64, resource_key="youtube:transcript:v1",
            fetched_at=NOW - timedelta(days=3)),
        row(provider="ytdlp", input_hash="b" * 64, resource_key="youtube:transcript:v1",
            fetched_at=NOW - timedelta(hours=1)),
        row(provider="other", input_hash="c" * 64, resource_key="youtube:transcript:v1",
            fetched_at=NOW, expires_at=NOW - timedelta(seconds=1)),  # newest, but expired
    ])
    assert run(fetch_cache.by_resource("youtube:transcript:v1")).provider == "ytdlp"


def test_by_resource_skips_empty_answers(table):
    # One provider having nothing doesn't mean another wouldn't.
    table([row(resource_key="youtube:transcript:v1", output=None, empty=True)])
    assert run(fetch_cache.by_resource("youtube:transcript:v1")) is None


def test_by_resource_misses(table):
    table([row()])
    assert run(fetch_cache.by_resource("reddit:post:other")) is None


# ---------------------------------------------------------------- put


def compiled(stmt) -> dict:
    return stmt.compile(dialect=postgresql.dialect()).params


def test_put_upserts_with_the_operations_ttl(table):
    session = table()
    run(fetch_cache.put(*KEY, output={"id": "abc123"}, resource_key="reddit:post:abc123", external_id="01M9"))
    assert session.committed
    (stmt,) = session.executed
    params = compiled(stmt)
    assert params["provider"] == "monid" and params["input_hash"] == "h" * 64
    assert params["output"] == {"id": "abc123"} and params["empty"] is False
    assert params["resource_key"] == "reddit:post:abc123" and params["external_id"] == "01M9"
    assert params["fetched_at"] == NOW and params["expires_at"] == NOW + timedelta(days=7)
    # Replaces an expired row under the same key rather than failing.
    sql = str(stmt.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (provider, endpoint, input_hash) DO UPDATE" in sql


def test_put_an_empty_answer(table):
    session = table()
    run(fetch_cache.put("monid", "/free/youtube/transcript", "t" * 64, output=None, empty=True))
    params = compiled(session.executed[0])
    assert params["empty"] is True and params["output"] is None
    assert params["expires_at"] == NOW + timedelta(days=30)


def test_put_refuses_an_unknown_operation(table):
    session = table()
    with pytest.raises(ValueError):
        run(fetch_cache.put("monid", "/free/reddit/user", "u" * 64, output={}))
    assert session.executed == []


# ---------------------------------------------------------------- failures


class BrokenSession(FakeSession):
    async def get(self, model, key):
        raise OSError("connection refused")

    async def scalars(self, stmt):
        raise OSError("connection refused")

    async def commit(self):
        raise OSError("connection refused")


def test_a_broken_table_is_a_miss_not_an_error(monkeypatch, caplog):
    monkeypatch.setattr(fetch_cache, "get_sessionmaker", lambda: lambda: BrokenSession())
    with caplog.at_level("ERROR", logger="virgil.fetch_cache"):
        assert run(fetch_cache.get(*KEY)) is None
        assert run(fetch_cache.by_resource("reddit:post:abc123")) is None
        run(fetch_cache.put(*KEY, output={}))  # logged, not raised
    assert [r.levelname for r in caplog.records if r.name == "virgil.fetch_cache"] == ["ERROR"] * 3

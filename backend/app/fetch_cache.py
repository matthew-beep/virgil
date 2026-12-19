"""The fetch cache: a fetcher's raw output kept until it expires. See FetchCache
in app/models.py and docs/specs/research-sources.md, Milestone 2 §3.

Rows are keyed by (provider, endpoint, input_hash) and read back only by that
provider's adapter, since outputs aren't normalized. `by_resource` answers "do
we already have this, from anyone?" and says which provider, so the caller can
pick the adapter.

The cache is an optimization: a read or write that fails is logged and treated
as a miss, never raised into the tool. It writes no ledger rows; the tools do.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db import get_sessionmaker
from app.models import FetchCache

logger = logging.getLogger("virgil.fetch_cache")

# How long each kind of operation is kept, by the endpoint's last path segment
# ("/free/youtube/transcript" -> "transcript"). An operation not listed raises:
# a new endpoint gets a TTL on purpose.
TTLS = {
    "search": timedelta(hours=24),
    "post": timedelta(days=7),
    "comments": timedelta(days=7),
    "video": timedelta(days=7),
    "transcript": timedelta(days=30),
}


@dataclass(frozen=True)
class Cached:
    provider: str
    endpoint: str
    output: Any
    empty: bool
    external_id: str | None
    fetched_at: datetime


def _now() -> datetime:
    return datetime.now(UTC)


def ttl_for(endpoint: str) -> timedelta:
    op = endpoint.rstrip("/").rsplit("/", 1)[-1]
    try:
        return TTLS[op]
    except KeyError:
        raise ValueError(f"no cache TTL for {endpoint!r}; add one to fetch_cache.TTLS") from None


def is_fresh(row: FetchCache, now: datetime) -> bool:
    return row.expires_at > now


def _cached(row: FetchCache) -> Cached:
    return Cached(row.provider, row.endpoint, row.output, row.empty, row.external_id, row.fetched_at)


async def get(provider: str, endpoint: str, input_hash: str) -> Cached | None:
    """This exact call's output, if kept and not expired. Empty answers count."""
    try:
        async with get_sessionmaker()() as session:
            row = await session.get(FetchCache, (provider, endpoint, input_hash))
    except Exception:
        logger.exception("fetch_cache read failed: %s %s", provider, endpoint)
        return None
    return _cached(row) if row is not None and is_fresh(row, _now()) else None


async def by_resource(resource_key: str) -> Cached | None:
    """The newest fresh, non-empty copy of a resource from any provider.

    An empty answer is skipped: one provider having nothing doesn't mean
    another wouldn't."""
    try:
        async with get_sessionmaker()() as session:
            rows = list(await session.scalars(select(FetchCache).where(FetchCache.resource_key == resource_key)))
    except Exception:
        logger.exception("fetch_cache read failed: %s", resource_key)
        return None
    now = _now()
    usable = [r for r in rows if is_fresh(r, now) and not r.empty]
    return _cached(max(usable, key=lambda r: r.fetched_at)) if usable else None


async def put(
    provider: str,
    endpoint: str,
    input_hash: str,
    *,
    output: Any,
    empty: bool = False,
    resource_key: str | None = None,
    external_id: str | None = None,
) -> None:
    """Keep a call's output for its operation's TTL, replacing any older copy.
    An unknown operation is a bug in the caller and raises."""
    now = _now()
    values = {
        "resource_key": resource_key,
        "output": None if empty else output,
        "empty": empty,
        "external_id": external_id,
        "fetched_at": now,
        "expires_at": now + ttl_for(endpoint),
    }
    stmt = insert(FetchCache).values(provider=provider, endpoint=endpoint, input_hash=input_hash, **values)
    # Upsert: the old row under this key has expired (or two calls raced).
    stmt = stmt.on_conflict_do_update(
        index_elements=[FetchCache.provider, FetchCache.endpoint, FetchCache.input_hash], set_=values
    )
    try:
        async with get_sessionmaker()() as session:
            await session.execute(stmt)
            await session.commit()
    except Exception:
        logger.exception("fetch_cache write failed: %s %s", provider, endpoint)

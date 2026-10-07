"""Postgres access: one connection pool for the process, sessions on top of it.

The engine is the pool — connections are opened lazily on first use and reused
across requests, so the TCP + SSL + login cost is paid once rather than per query.
It's disposed in main.py's lifespan when the backend shuts down.

Sessions borrow a connection at their first query and return it on commit, so
commit before anything slow (like streaming a reply) or the connection stays
checked out — with a transaction open — the whole time.

Schema lives in app/models.py; see "docs/specs/Migration Process and Schema.md".
"""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings


def async_database_url() -> str:
    """DATABASE_URL with SQLAlchemy's asyncpg driver prefix.

    .env.local holds a plain postgresql:// URL (what psql and asyncpg expect);
    SQLAlchemy needs postgresql+asyncpg:// to know which driver to use.
    """
    url = make_url(get_settings().database_url).set(drivername="postgresql+asyncpg")
    return url.render_as_string(hide_password=False)


@lru_cache
def get_engine() -> AsyncEngine:
    """One engine (and connection pool) for the whole process."""
    return create_async_engine(
        async_database_url(),
        # Pool size stays at SQLAlchemy's defaults (5 open, +10 overflow) — plenty
        # for one user.
        # Fail fast if central is unreachable instead of hanging a request.
        connect_args={"timeout": 5},
        # Check a pooled connection is still alive before handing it out. Costs a
        # round trip per checkout, but a Postgres restart on central otherwise
        # leaves dead connections in the pool that fail the next request.
        pool_pre_ping=True,
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False: by default SQLAlchemy marks loaded objects stale on
    # commit and reloads them on next access — which in async code raises instead.
    # Off, a row you just saved is still readable after the commit.
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, closed when the request ends.

    For quick endpoints only. Anything that streams opens its own short sessions
    via get_sessionmaker() so no connection is held while it waits.
    """
    async with get_sessionmaker()() as session:
        yield session


# Use as a parameter type: `async def endpoint(session: SessionDep)`.
SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def check_health() -> str:
    """'ok' if a row round-trips through Postgres, otherwise a short reason.

    Goes through the pool, so it tests the same connections requests use. The
    temp table is ON COMMIT DROP because pooled connections stay open — without
    it the next check would find the table already there.
    """
    try:
        conn = await get_engine().connect()
    except (OSError, TimeoutError) as exc:
        return f"unreachable: {type(exc).__name__}"
    except DBAPIError as exc:
        # Reached the server but it refused us — e.g. InvalidPasswordError.
        return f"rejected: {_cause_name(exc)}"
    try:
        async with conn.begin():
            await conn.execute(text("CREATE TEMP TABLE health_check (value int) ON COMMIT DROP"))
            await conn.execute(text("INSERT INTO health_check VALUES (1)"))
            value = await conn.scalar(text("SELECT value FROM health_check"))
    except DBAPIError as exc:
        return f"error: {_cause_name(exc)}"
    finally:
        await conn.close()  # back to the pool, not actually closed
    return "ok" if value == 1 else "error: round-trip mismatch"


def _cause_name(exc: DBAPIError) -> str:
    # SQLAlchemy wraps asyncpg's exception twice; the original (e.g.
    # InvalidPasswordError) is the cause of the adapter's wrapper.
    original = exc.orig.__cause__ or exc.orig
    return type(original).__name__

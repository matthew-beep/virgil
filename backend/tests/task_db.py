"""A real Postgres for the tests that need one: the task and diagram tests.

Every other test uses fakes. These run against `virgil_test`, a separate database
on the same server as the dev database, and must never reach `virgil` itself:

- The URL is DATABASE_URL with its database name swapped for `virgil_test`, so
  no new setting or password is needed.
- `task_db_url()` refuses any other name, and these helpers build their
  own engine; they never use app.db's.
- The first use in a run brings `virgil_test` up to the latest migration.
- Each test starts from empty task, diagram and event tables and two fresh users (the
  rest of a user's rows go with them), so it can check
  that one user can't see another's tasks or diagrams.

If the server can't be reached (offline, Tailscale down), the tests are skipped
with the reason, so the rest of the suite still runs anywhere.

Use it from a test like the other async tests do:

    def test_something():
        async def body(db):
            async with db.session() as s:
                ...
        run_db(body)
"""

import asyncio
import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings

TEST_DATABASE = "virgil_test"
BACKEND = Path(__file__).resolve().parent.parent

_ready: bool | None = None
_skip_reason = ""


def task_db_url() -> str:
    """DATABASE_URL pointed at virgil_test, with the asyncpg driver."""
    url = make_url(get_settings().database_url).set(drivername="postgresql+asyncpg", database=TEST_DATABASE)
    # The guard: whatever happens above, never hand out another database.
    if url.database != TEST_DATABASE:
        raise RuntimeError(f"Refusing to run database tests against {url.database!r}")
    return url.render_as_string(hide_password=False)


def _migrate() -> None:
    """`alembic upgrade head` against virgil_test, in its own process.

    Alembic reads DATABASE_URL through app settings, and an environment variable
    beats .env.local, so the child process sees only the test database.
    """
    plain = make_url(task_db_url()).set(drivername="postgresql").render_as_string(hide_password=False)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": plain},
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        # stderr can quote the URL; keep only the last line, which names the error.
        last = (result.stderr.strip().splitlines() or ["no output"])[-1]
        raise RuntimeError(f"Migrating {TEST_DATABASE} failed: {last}")


async def _reachable() -> str:
    engine = create_async_engine(task_db_url(), poolclass=NullPool, connect_args={"timeout": 5})
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return ""
    except Exception as exc:  # unreachable, refused, no such database
        return f"{TEST_DATABASE} unavailable: {type(exc).__name__}"
    finally:
        await engine.dispose()


def _ensure_ready() -> None:
    """Once per run: check the server answers, then migrate. Skips if it doesn't."""
    global _ready, _skip_reason
    if _ready is None:
        _skip_reason = asyncio.run(_reachable())
        if not _skip_reason:
            _migrate()
        _ready = not _skip_reason
    if not _ready:
        pytest.skip(_skip_reason)


@dataclass
class Db:
    session: async_sessionmaker[AsyncSession]
    user_id: uuid.UUID
    other_user_id: uuid.UUID


async def _fresh(session: async_sessionmaker[AsyncSession]) -> Db:
    async with session() as s, s.begin():
        # virgil_test holds nothing worth keeping: empty the users too (CASCADE
        # clears whatever points at them), and restart task numbers at 1.
        await s.execute(text("TRUNCATE users, task_changes, tasks, projects, diagram_versions, diagrams, events RESTART IDENTITY CASCADE"))
        ids = []
        for _ in range(2):
            ids.append(
                await s.scalar(
                    text("INSERT INTO users (username) VALUES (:name) RETURNING id"),
                    {"name": f"test-{uuid.uuid4().hex[:12]}"},
                )
            )
    return Db(session=session, user_id=ids[0], other_user_id=ids[1])


def run_db(body) -> None:
    """Run `await body(db)` on a fresh virgil_test, in its own event loop."""
    _ensure_ready()

    async def main():
        engine = create_async_engine(task_db_url(), poolclass=NullPool, connect_args={"timeout": 5})
        try:
            db = await _fresh(async_sessionmaker(engine, expire_on_commit=False))
            await body(db)
        finally:
            await engine.dispose()

    asyncio.run(main())

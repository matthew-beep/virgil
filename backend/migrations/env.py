"""Alembic's entry point — run by every `alembic` command, from backend/.

Connects to the same database as the app (DATABASE_URL from .env.local, via
app.db), and compares against app/models.py for --autogenerate. The URL is never
written into alembic.ini, so no password ends up in git.

See "docs/specs/Migration Process and Schema.md" for the workflow.
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.db import async_database_url
from app.models import Base

config = context.config

# Logging levels come from alembic.ini.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# What the tables should look like — autogenerate diffs this against the live database.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    context.configure(
        url=async_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # Its own short-lived engine, not the app's pool: a migration is a one-off
    # command, so NullPool opens one connection and closes it when done.
    engine = create_async_engine(async_database_url(), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())

"""Create a user row. Run once, from backend/ with the venv active:

    python -m app.scripts.create_user matthew

The database is shared, so this is once ever — not once per dev machine.
Accounts are only created from the command line, never through the API
(Phase 6 keeps that rule when real auth arrives).
"""

import asyncio
import sys

from sqlalchemy import select

from app import db
from app.models import User


async def create_user(username: str) -> None:
    async with db.get_sessionmaker()() as session:
        existing = await session.scalar(select(User).where(User.username == username))
        if existing:
            print(f"User '{username}' already exists: {existing.id}")
            return
        user = User(username=username)
        session.add(user)
        await session.commit()
        # The id comes from Postgres (gen_random_uuid()), so it's only known after the insert.
        await session.refresh(user)
        print(f"Created user '{username}': {user.id}")


async def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m app.scripts.create_user <username>")
    try:
        await create_user(sys.argv[1])
    finally:
        await db.get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())

"""Create a project for a user. Run from backend/ with the venv active:

    python -m app.scripts.create_project matthew "Virgil"

Claude can file tasks under a project but never make one (MCP Server.md §4.4),
so projects come from here or the /projects page. See docs/specs/Projects.md.
"""

import asyncio
import sys

from app import api_tokens, db, projects
from app.errors import RequestError


async def main() -> None:
    if len(sys.argv) != 3:
        sys.exit('usage: python -m app.scripts.create_project <username> "<project name>"')
    sessions = db.get_sessionmaker()
    try:
        user_id = await api_tokens.user_id_for(sessions, sys.argv[1])
        project = await projects.create_project(sessions, user_id, sys.argv[2])
        print(f"Created project {project['name']!r} for {sys.argv[1]}.")
    except (api_tokens.TokenError, RequestError) as exc:
        sys.exit(str(exc))
    finally:
        await db.get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())

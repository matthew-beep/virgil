"""Who is making this request.

No real auth until Phase 6: every request is the DEV_USERNAME user, whose id
main.py's lifespan looks up once at startup. Endpoints depend on
`CurrentUserId` and filter every query by it, so Phase 6 changes only the body
of `current_user_id` — not the endpoints.
"""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from app import request_context


async def current_user_id(request: Request) -> UUID:
    # async so FastAPI calls it directly instead of in a threadpool.
    uid = request.app.state.dev_user_id
    # For whatever records an event later in this request (the middleware's
    # http.error) without being handed the id.
    request_context.user_id.set(uid)
    return uid


# Use as a parameter type: `async def endpoint(user_id: CurrentUserId)`.
CurrentUserId = Annotated[UUID, Depends(current_user_id)]


def is_admin(user_id: UUID) -> bool:
    """Whether the user sees what belongs to no one: the server's log lines,
    events with no owner (docs/specs/Users.md §4). No roles until that's built:
    the one user is the admin."""
    return True

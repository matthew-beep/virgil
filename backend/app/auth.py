"""Who is making this request.

No real auth until Phase 6: every request is the DEV_USERNAME user, whose id
main.py's lifespan looks up once at startup. Endpoints depend on
`CurrentUserId` and filter every query by it, so Phase 6 changes only the body
of `current_user_id` — not the endpoints.
"""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request


async def current_user_id(request: Request) -> UUID:
    # async so FastAPI calls it directly instead of in a threadpool.
    return request.app.state.dev_user_id


# Use as a parameter type: `async def endpoint(user_id: CurrentUserId)`.
CurrentUserId = Annotated[UUID, Depends(current_user_id)]

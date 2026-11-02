"""GET /api/events — read the event log, newest first, one page at a time.

Every filter is optional and they combine. Paged by id rather than offset:
uuid7s sort by time, so `id < before` is the next page, stays fast at any
depth, and doesn't shift as new rows land. See docs/specs/"Event Log.md" §6.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import or_, select

from app.auth import CurrentUserId
from app.db import SessionDep
from app.models import LogEvent
from app.schemas import EventOut, EventPage

router = APIRouter(prefix="/events", tags=["events"])


@router.get("")
async def list_events(
    session: SessionDep,
    user_id: CurrentUserId,
    job_id: UUID | None = None,
    conversation_id: UUID | None = None,
    request_id: str | None = None,
    level: Literal["info", "warning", "error"] | None = None,
    # Repeatable: ?kind=llm.call&kind=reply.saved
    kind: Annotated[list[str] | None, Query()] = None,
    # Also rows with no user: a crash before auth ran. Admin-only once Phase 6
    # brings more than one user.
    include_unowned: bool = False,
    before: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> EventPage:
    owner = LogEvent.user_id == user_id
    query = select(LogEvent).where(or_(owner, LogEvent.user_id.is_(None)) if include_unowned else owner)
    if job_id is not None:
        query = query.where(LogEvent.job_id == job_id)
    if conversation_id is not None:
        query = query.where(LogEvent.conversation_id == conversation_id)
    if request_id is not None:
        query = query.where(LogEvent.request_id == request_id)
    if level is not None:
        query = query.where(LogEvent.level == level)
    if kind:
        query = query.where(LogEvent.kind.in_(kind))
    if before is not None:
        query = query.where(LogEvent.id < before)
    # One extra row says whether another page exists, so the last page never
    # hands out a cursor to an empty one.
    rows = list(await session.scalars(query.order_by(LogEvent.id.desc()).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]
    return EventPage(
        events=[EventOut.model_validate(row) for row in rows],
        next_before=rows[-1].id if more else None,
    )

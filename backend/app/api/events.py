"""GET /api/events — read the event log, newest first, one page at a time.

Every filter is optional and they combine. Paged by id rather than offset (see
query_events). The query lives in app/observability.py, shared with the
Observability Agent's tools. See docs/specs/"Event Log.md" §6, Monitor.md §10.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query

from app.auth import CurrentUserId
from app.db import SessionDep
from app.observability import query_events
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
    # A time range: at or after `since`, before `until`. ISO times with an offset.
    since: datetime | None = None,
    until: datetime | None = None,
    # Anywhere in the event's own fields (data), ignoring case.
    text: str | None = None,
    # Also rows with no user: a crash before auth ran. Admin-only once Phase 6
    # brings more than one user.
    include_unowned: bool = False,
    before: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> EventPage:
    rows, next_before = await query_events(
        session,
        user_id,
        include_unowned=include_unowned,
        since=since,
        until=until,
        level=level,
        kind=kind,
        job_id=job_id,
        conversation_id=conversation_id,
        request_id=request_id,
        text=text,
        before=before,
        limit=limit,
    )
    return EventPage(events=[EventOut.model_validate(row) for row in rows], next_before=next_before)

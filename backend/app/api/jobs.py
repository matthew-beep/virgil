"""/api/jobs — list turns, see one start to finish, follow it live, or stop it.

GET "": the turns list. GET /{id}/timeline: one job's events, steps and server
lines merged (docs/specs/Monitor.md §9–10). POST /seen: mark finished jobs
seen (§13.1).

GET /{id}/stream: a first connection starts at the beginning of the log; a
reconnect sends Last-Event-ID and gets only what came after. A job that's left
the registry is answered from its jobs row. POST /{id}/cancel stops a running
job. See docs/specs/"Job Execution.md" §6–7.
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app import jobs, models
from app.auth import CurrentUserId
from app.db import SessionDep, get_sessionmaker
from app.event_log import record_event
from app.events import emit_sse, error_event
from app.jobs import Watched, get_job
from app.observability import mark_seen, recent_turns, turn_timeline
from app.schemas import MarkedSeen, MarkSeen, TimelineOut, TurnOut

router = APIRouter(prefix="/jobs", tags=["jobs"])

NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "Job not found, or not yours"}}


def parse_job_id(job_id: str) -> UUID:
    """The path id as a UUID; one that isn't names no job: 404, not 422."""
    try:
        return UUID(job_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found") from None


JobIdPath = Annotated[UUID, Depends(parse_job_id)]


@router.get(
    "/{job_id}/stream",
    response_class=StreamingResponse,
    responses={**NOT_FOUND, 200: {"content": {"text/event-stream": {}}, "description": "The job's events as SSE"}},
)
async def stream_job(
    job_id: JobIdPath,
    user_id: CurrentUserId,
    # The id of the last event the client received; 0 = from the start.
    last_event_id: Annotated[int, Header(ge=0)] = 0,
) -> StreamingResponse:
    job = get_job(job_id)
    if job is not None:
        if job.user_id != user_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
        events = job.watch(after=last_event_id)
    else:
        # Finished and past its grace period, or from before a restart: only
        # the row is left.
        row = await _load_row(job_id, user_id)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
        events = _from_row(row)
    return StreamingResponse(
        (emit_sse(event_id, event) async for event_id, event in events),
        media_type="text/event-stream",
        # Keep proxies from buffering the stream into one lump.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("")
async def list_turns(
    session: SessionDep,
    user_id: CurrentUserId,
    # Started at or after `since`, before `until`. ISO times with an offset.
    since: datetime | None = None,
    until: datetime | None = None,
    conversation_id: UUID | None = None,
    status: Literal["running", "done", "error", "cancelled"] | None = None,
    # "unseen": only finished jobs not yet seen (§13.1).
    state: Literal["unseen"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[TurnOut]:
    """The user's jobs, newest first: what each was asked, what it ran, how
    long it took (docs/specs/Monitor.md §10)."""
    turns = await recent_turns(
        session,
        user_id,
        since=since,
        until=until,
        conversation_id=conversation_id,
        status=status,
        unseen=state == "unseen",
        limit=limit,
    )
    return [TurnOut.model_validate(turn) for turn in turns]


@router.post("/seen")
async def mark_jobs_seen(body: MarkSeen, session: SessionDep, user_id: CurrentUserId) -> MarkedSeen:
    """Mark finished jobs seen: some by id, a conversation's, or all
    (docs/specs/Monitor.md §13.1). Running jobs and other users' are left
    alone; marking a seen job again changes nothing."""
    marked = await mark_seen(
        session,
        user_id,
        job_ids=body.job_ids,
        conversation_id=body.conversation_id,
    )
    await session.commit()
    return MarkedSeen(marked=marked)


@router.get("/{job_id}/timeline", responses=NOT_FOUND)
async def get_timeline(
    job_id: JobIdPath,
    session: SessionDep,
    user_id: CurrentUserId,
    # Server lines too, from the log file (admins only).
    lines: bool = True,
) -> TimelineOut:
    """One job start to finish: its events, steps and server lines in time
    order, live or past (docs/specs/Monitor.md §9)."""
    timeline = await turn_timeline(session, user_id, job_id, lines=lines)
    if timeline is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return TimelineOut.model_validate(timeline)


@router.post("/{job_id}/cancel", status_code=status.HTTP_204_NO_CONTENT, responses=NOT_FOUND)
async def cancel_job(job_id: JobIdPath, user_id: CurrentUserId) -> Response:
    """Stop a running job. Returns once it has recorded how it ended (up to
    ~5s), so a refetch right after sees what it saved. A finished job is a no-op.
    """
    job = get_job(job_id)
    if job is not None and job.user_id == user_id:
        if job.terminal is None:
            record_event("job.cancel_requested", user_id=user_id, conversation_id=job.conversation_id, job_id=job.id)
        await jobs.cancel(job)
    elif await _load_row(job_id, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _load_row(job_id: UUID, user_id: UUID) -> models.Job | None:
    async with get_sessionmaker()() as session:
        return await session.scalar(select(models.Job).where(models.Job.id == job_id, models.Job.user_id == user_id))


async def _from_row(row: models.Job) -> AsyncIterator[Watched]:
    """The terminal event rebuilt from the jobs row, then `end`.

    No stats and no id: the client refetches whatever the job produced, and a
    client that already saw the terminal event just refetches again.
    """
    if row.status in ("done", "cancelled"):
        terminal = {"type": row.status}
    else:
        # `running` with no job in memory: its final status was never written
        # (the database write failed). Startup cleanup will mark it error.
        terminal = error_event(row.error or "Something went wrong.")
    yield None, terminal
    yield None, {"type": "end"}

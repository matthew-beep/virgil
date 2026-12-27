"""The questions the Monitor's endpoints and the Observability Agent both ask,
asked once: events by filter, a turn start to finish, recent turns. Each takes
a session and the user, and returns plain data; how much of it to show, and
how to trim it for a model, is the caller's business. See docs/specs/Monitor.md §10.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Text, cast, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import monitor
from app.models import Conversation, DecisionLog, Job, LogEvent, Message
from app.stages import build_stages, slim

# A turn's question, cut here: enough to recognize it in a list.
QUESTION_CHARS = 300
# A turn's server lines are looked for this far either side of its job.
LINES_MARGIN = timedelta(seconds=5)
# The events a turn's stages are built from (app/stages.py).
STAGE_EVENTS = (
    "llm.call", "llm.first_token", "tool.call", "decision.made", "decision.failed",
    "reply.saved", "reply.empty", "reply.cut_short", "reply.save_failed",
)
# record_event's log line for each event (app/event_log.py).
EVENTS_LOGGER = "virgil.events"
LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
# A job its owner hasn't seen: finished, and not marked (Monitor §13.1).
UNSEEN = (Job.status != "running") & Job.seen_at.is_(None)


async def query_events(
    session: AsyncSession,
    user_id: UUID,
    *,
    include_unowned: bool = False,
    since: datetime | None = None,
    until: datetime | None = None,
    level: str | None = None,
    kind: list[str] | None = None,
    job_id: UUID | None = None,
    conversation_id: UUID | None = None,
    request_id: str | None = None,
    text: str | None = None,
    before: UUID | None = None,
    exclude_job_id: UUID | None = None,
    exclude_request_id: str | None = None,
    limit: int = 100,
) -> tuple[list[LogEvent], UUID | None]:
    """Events newest first, and the `before` for the next page (None on the last).

    Paged by id rather than offset: uuid7s sort by time, so `id < before` is
    the next page, stays fast at any depth, and doesn't shift as rows land.

    `exclude_job_id` and `exclude_request_id` leave one job's events out (and
    the request that started it), in the query, so they never use up the limit:
    the Observability Agent's tools never report their own run.
    """
    owner = LogEvent.user_id == user_id
    query = select(LogEvent).where(or_(owner, LogEvent.user_id.is_(None)) if include_unowned else owner)
    if since is not None:
        query = query.where(LogEvent.at >= since)
    if until is not None:
        query = query.where(LogEvent.at < until)
    if level is not None:
        query = query.where(LogEvent.level == level)
    if kind:
        query = query.where(LogEvent.kind.in_(kind))
    if job_id is not None:
        query = query.where(LogEvent.job_id == job_id)
    if conversation_id is not None:
        query = query.where(LogEvent.conversation_id == conversation_id)
    if request_id is not None:
        query = query.where(LogEvent.request_id == request_id)
    if text:
        # Anywhere in the event's own fields: a message, a path, a traceback.
        query = query.where(cast(LogEvent.data, Text).icontains(text, autoescape=True))
    if before is not None:
        query = query.where(LogEvent.id < before)
    if exclude_job_id is not None:
        query = query.where(or_(LogEvent.job_id.is_(None), LogEvent.job_id != exclude_job_id))
    if exclude_request_id is not None:
        query = query.where(or_(LogEvent.request_id.is_(None), LogEvent.request_id != exclude_request_id))
    # One extra row says whether another page exists, so the last page never
    # hands out a cursor to an empty one.
    rows = list(await session.scalars(query.order_by(LogEvent.id.desc()).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, rows[-1].id if more else None


async def turn_timeline(
    session: AsyncSession, user_id: UUID, job_id: UUID, *, lines: bool = True
) -> dict[str, Any] | None:
    """One job's events, steps and server lines, merged in time order (spec §9).
    None if there's no such job or it isn't the user's."""
    job = await session.scalar(select(Job).where(Job.id == job_id, Job.user_id == user_id))
    if job is None:
        return None
    # The request that started the job. Its own events (message.sent and the
    # rest) were recorded before the job existed, so carry only this id.
    request_id = await session.scalar(
        select(LogEvent.request_id)
        .where(LogEvent.job_id == job_id, LogEvent.request_id.is_not(None))
        .order_by(LogEvent.at)
        .limit(1)
    )
    started_by_request = (
        (LogEvent.request_id == request_id) & LogEvent.job_id.is_(None) if request_id else False
    )
    events = list(
        await session.scalars(
            select(LogEvent)
            .where(LogEvent.user_id == user_id, or_(LogEvent.job_id == job_id, started_by_request))
            .order_by(LogEvent.at, LogEvent.id)
        )
    )
    steps = list(
        await session.scalars(select(DecisionLog).where(DecisionLog.job_id == job_id).order_by(DecisionLog.round))
    )
    found_lines: list[dict] = []
    if lines:
        # Read by time first: only the files covering the job, then its ids.
        found_lines = await read_server_lines(
            since=job.created_at - LINES_MARGIN,
            until=(job.finished_at or datetime.now(UTC)) + LINES_MARGIN,
            job_id=job.id.hex,
            request_id=request_id,
        )
        # Each event's own log line says what its entry already does, structured.
        found_lines = [line for line in found_lines if line.get("logger") != EVENTS_LOGGER]
    return {
        "job_id": job.id,
        "type": job.type,
        "conversation_id": job.conversation_id,
        "request_id": request_id,
        "status": job.status,
        "error": job.error,
        "created_at": job.created_at,
        "finished_at": job.finished_at,
        "entries": merge_timeline(events, steps, found_lines),
        "stages": build_stages(job, events, datetime.now(UTC)),
    }


def merge_timeline(events: list[LogEvent], steps: list[DecisionLog], lines: list[dict]) -> list[dict]:
    """The three sources as one list of entries, oldest first.

    A step's time is its row's created_at, written just after it finished, so
    it sorts by its end. The sort is stable: steps keep their round order on a
    tie, and each source keeps its own order.
    """
    entries = [
        {"source": "event", "at": e.at, "kind": e.kind, "level": e.level, "latency_ms": None, "data": e.data}
        for e in events
    ]
    entries += [
        {
            "source": "step",
            "at": s.created_at,
            "kind": step_kind(s.decision),
            "level": "info",
            "latency_ms": s.latency_ms,
            "data": s.decision,
        }
        for s in steps
    ]
    entries += [
        {
            "source": "line",
            "at": datetime.fromisoformat(line["at"]),
            "kind": line["logger"],
            "level": line["level"].lower(),
            "latency_ms": None,
            "data": {"message": line["message"], "exc": line.get("exc")},
        }
        for line in lines
    ]
    return sorted(entries, key=lambda entry: entry["at"])


def step_kind(decision: dict) -> str:
    """`decision` (the orchestrator's), `agent_decision` (an agent's own, which
    names its agent) or `tool`, as the live steps are named."""
    kind = decision.get("kind", "decision")
    return "agent_decision" if kind == "decision" and "agent" in decision else kind


async def mark_seen(
    session: AsyncSession,
    user_id: UUID,
    *,
    job_ids: list[UUID] | None = None,
    conversation_id: UUID | None = None,
) -> int:
    """Mark the user's unseen jobs seen: the ones named, a conversation's, or,
    with neither, all of them. Returns how many changed. Doesn't commit."""
    query = update(Job).where(Job.user_id == user_id, UNSEEN)
    if job_ids is not None:
        query = query.where(Job.id.in_(job_ids))
    if conversation_id is not None:
        query = query.where(Job.conversation_id == conversation_id)
    result = await session.execute(query.values(seen_at=func.now()))
    return result.rowcount


async def recent_turns(
    session: AsyncSession,
    user_id: UUID,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    conversation_id: UUID | None = None,
    status: str | None = None,
    unseen: bool = False,
    exclude_job_id: UUID | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Jobs newest first, each with its question, the agents and tools it ran,
    and the reply's timings (spec §10). `unseen`: only finished jobs not yet
    seen (§13.1). `exclude_job_id`: leave one job out (the caller's own)."""
    # The user message the job answers: the last one in its conversation up to
    # when the job was created (same transaction, so the same now()).
    question = (
        select(func.left(Message.content, QUESTION_CHARS))
        .where(
            Message.conversation_id == Job.conversation_id,
            Message.role == "user",
            Message.created_at <= Job.created_at,
        )
        .order_by(Message.id.desc())
        .limit(1)
        .correlate(Job)
        .scalar_subquery()
    )
    query = (
        select(Job, Conversation.title, question)
        .outerjoin(Conversation, Conversation.id == Job.conversation_id)
        .where(Job.user_id == user_id)
    )
    if since is not None:
        query = query.where(Job.created_at >= since)
    if until is not None:
        query = query.where(Job.created_at < until)
    if conversation_id is not None:
        query = query.where(Job.conversation_id == conversation_id)
    if status is not None:
        query = query.where(Job.status == status)
    if unseen:
        query = query.where(UNSEEN)
    if exclude_job_id is not None:
        query = query.where(Job.id != exclude_job_id)
    rows =(await session.execute(query.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit))).all()
    if not rows:
        return []

    job_ids = [job.id for job, _, _ in rows]
    steps = list(
        await session.scalars(
            select(DecisionLog).where(DecisionLog.job_id.in_(job_ids)).order_by(DecisionLog.job_id, DecisionLog.round)
        )
    )
    events = list(
        await session.scalars(
            select(LogEvent)
            .where(LogEvent.job_id.in_(job_ids), LogEvent.kind.in_(STAGE_EVENTS))
            .order_by(LogEvent.at, LogEvent.id)
        )
    )
    now = datetime.now(UTC)
    return [
        summarize_turn(
            job, title, text, [s for s in steps if s.job_id == job.id], [e for e in events if e.job_id == job.id], now
        )
        for job, title, text in rows
    ]


def summarize_turn(
    job: Job,
    title: str | None,
    question: str | None,
    steps: list[DecisionLog],
    events: list[LogEvent],
    now: datetime | None = None,
) -> dict[str, Any]:
    """One turn for a list: what was asked, what ran, how long it took, and its
    stages, slim. `events` are the job's STAGE_EVENTS, oldest first."""
    agents: list[str] = []
    tools: list[dict[str, Any]] = []
    for step in steps:
        d = step.decision
        kind = step_kind(d)
        if kind == "decision" and d.get("next_action") and d["next_action"] not in agents:
            agents.append(d["next_action"])
        elif kind == "tool":
            tools.append({"agent": d.get("agent"), "name": d.get("name"), "ok": bool(d.get("ok")), "latency_ms": step.latency_ms})
    calls = [e for e in events if e.kind == "llm.call" and (e.data or {}).get("name") == "chat_reply"]
    reply = calls[-1].data if calls else {}
    finished = job.finished_at
    return {
        "job_id": job.id,
        "type": job.type,
        "conversation_id": job.conversation_id,
        "conversation_title": title,
        "question": question,
        "status": job.status,
        "error": job.error,
        "created_at": job.created_at,
        "finished_at": finished,
        "seen": job.status == "running" or job.seen_at is not None,
        "duration_ms": round((finished - job.created_at).total_seconds() * 1000) if finished else None,
        "agents": agents,
        "tools": tools,
        "ttft_ms": reply.get("ttft_ms"),
        "gen_per_sec": reply.get("gen_per_sec"),
        "stages": [slim(stage) for stage in build_stages(job, events, now or datetime.now(UTC))],
    }


class AmbiguousJobRef(ValueError):
    """A short id that starts more than one of the user's jobs."""


async def resolve_job_ref(session: AsyncSession, user_id: UUID, ref: str) -> UUID | None:
    """A job of the user's from its full id or the start of it (the 8 characters
    the log tags show), dashes or not. None if no job of theirs matches, so
    another user's job looks the same as no job."""
    prefix = _norm(ref.strip())
    if len(prefix) < 6 or any(c not in "0123456789abcdef" for c in prefix):
        return None
    ids = list(
        await session.scalars(
            select(Job.id)
            .where(Job.user_id == user_id, func.replace(cast(Job.id, Text), "-", "").startswith(prefix))
            .limit(2)
        )
    )
    if len(ids) > 1:
        raise AmbiguousJobRef(f"{ref!r} starts more than one job: give more of the id.")
    return ids[0] if ids else None


async def previous_job(session: AsyncSession, user_id: UUID, job_id: UUID) -> UUID | None:
    """The job before this one in the same conversation, or None."""
    job = await session.scalar(select(Job).where(Job.id == job_id, Job.user_id == user_id))
    if job is None or job.conversation_id is None:
        return None
    return await session.scalar(
        select(Job.id)
        .where(Job.user_id == user_id, Job.conversation_id == job.conversation_id, Job.created_at < job.created_at)
        .order_by(Job.created_at.desc())
        .limit(1)
    )


async def last_error_job(session: AsyncSession, user_id: UUID, *, exclude_job_id: UUID | None = None) -> UUID | None:
    """The user's most recent job that ended in an error."""
    query = select(Job.id).where(Job.user_id == user_id, Job.status == "error")
    if exclude_job_id is not None:
        query = query.where(Job.id != exclude_job_id)
    return await session.scalar(query.order_by(Job.created_at.desc()).limit(1))


# ---- Server lines (spec §6): the log file, or the buffer without one ----


async def read_server_lines(**filters: Any) -> list[dict]:
    """server_lines without blocking the loop: the file is read on a thread.
    The buffer (no file) is read here, on the loop that writes it."""
    if monitor.log_dir() is None:
        return server_lines(**filters)
    return await asyncio.to_thread(server_lines, **filters)


def server_lines(
    *,
    last_n: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    level: str | None = None,
    logger: str | None = None,
    text: str | None = None,
    job_id: str | None = None,
    request_id: str | None = None,
) -> list[dict]:
    """Lines oldest first, from the log file (or the in-memory buffer when
    there's no file).

    `level` is a minimum; `logger` a prefix (`virgil` matches `virgil.http`);
    `text` anywhere in the message or traceback, ignoring case. `job_id` and
    `request_id` match the start of a line's id, with or without dashes, so an
    8-character short id works; given both, a line matching either is kept
    (a turn's lines, before and after its job started). `last_n` keeps the
    newest n of what matched.
    """
    minimum = LEVELS.get(level.upper(), 0) if level else 0
    want_ids = [(key, _norm(value)) for key, value in (("job_id", job_id), ("request_id", request_id)) if value]
    needle = text.lower() if text else None

    def keep(line: dict) -> bool:
        at = datetime.fromisoformat(line["at"])
        if (since and at < since) or (until and at >= until):
            return False
        if LEVELS.get(line.get("level", ""), 0) < minimum:
            return False
        name = line.get("logger") or ""
        if logger and name != logger and not name.startswith(logger + "."):
            return False
        if want_ids and not any(line.get(key) and _norm(line[key]).startswith(v) for key, v in want_ids):
            return False
        if needle and needle not in (line.get("message") or "").lower() and needle not in (line.get("exc") or "").lower():
            return False
        return True

    found = [line for line in _all_lines(since) if keep(line)]
    return found[-last_n:] if last_n else found


def earliest_line_at() -> datetime | None:
    """How far back lines reach: the first line of the oldest file (or of the
    buffer). Anything asked for before this isn't there."""
    for line in _all_lines(None):
        return datetime.fromisoformat(line["at"])
    return None


def _all_lines(since: datetime | None):
    directory = monitor.log_dir()
    if directory is None:
        yield from list(monitor._buffer)
        return
    for path in _log_files(directory, since):
        with path.open(encoding="utf-8") as f:
            for raw in f:
                try:
                    yield json.loads(raw)
                except ValueError:
                    # A line cut short by a crash mid-write.
                    continue


def _log_files(directory, since: datetime | None) -> list:
    """Oldest first: the rotated files (server.jsonl.YYYY-MM-DD), then today's.

    A rotated file holds lines up to the end of the day it's named for, so one
    named for a day before `since` is skipped unread. (It can hold older days
    too, after a quiet spell with nothing logged, so the name only rules files
    out by their end, never by their start.)
    """
    current = directory / monitor.LOG_FILE
    rotated = []
    for path in directory.glob(monitor.LOG_FILE + ".*"):
        try:
            day = datetime.strptime(path.name.rsplit(".", 1)[1], "%Y-%m-%d").date()
        except ValueError:
            continue
        if since is None or day >= since.astimezone(UTC).date():
            rotated.append((day, path))
    files = [path for _, path in sorted(rotated)]
    return files + [current] if current.exists() else files


def _norm(value: str) -> str:
    return value.replace("-", "").lower()

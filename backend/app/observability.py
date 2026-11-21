"""The questions the Monitor's endpoints and the Observability Agent both ask,
asked once: events by filter, a turn start to finish, recent turns. Each takes
a session and the user, and returns plain data; how much of it to show, and
how to trim it for a model, is the caller's business. See docs/specs/Monitor.md §10.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, DecisionLog, Job, LogEvent, Message

# A turn's question, cut here: enough to recognize it in a list.
QUESTION_CHARS = 300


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
    limit: int = 100,
) -> tuple[list[LogEvent], UUID | None]:
    """Events newest first, and the `before` for the next page (None on the last).

    Paged by id rather than offset: uuid7s sort by time, so `id < before` is
    the next page, stays fast at any depth, and doesn't shift as rows land.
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
    server_lines: list[dict] = []
    if lines:
        # Step 5: from the log file, by the job's time window.
        server_lines = []
    return {
        "job_id": job.id,
        "type": job.type,
        "conversation_id": job.conversation_id,
        "request_id": request_id,
        "status": job.status,
        "error": job.error,
        "created_at": job.created_at,
        "finished_at": job.finished_at,
        "entries": merge_timeline(events, steps, server_lines),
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


async def recent_turns(
    session: AsyncSession,
    user_id: UUID,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    conversation_id: UUID | None = None,
    status: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Jobs newest first, each with its question, the agents and tools it ran,
    and the reply's timings (spec §10)."""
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
    rows = (await session.execute(query.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit))).all()
    if not rows:
        return []

    job_ids = [job.id for job, _, _ in rows]
    steps = list(
        await session.scalars(
            select(DecisionLog).where(DecisionLog.job_id.in_(job_ids)).order_by(DecisionLog.job_id, DecisionLog.round)
        )
    )
    calls = list(
        await session.scalars(
            select(LogEvent).where(
                LogEvent.job_id.in_(job_ids),
                LogEvent.kind == "llm.call",
                LogEvent.data["name"].astext == "chat_reply",
            )
        )
    )
    return [
        summarize_turn(job, title, text, [s for s in steps if s.job_id == job.id], [c for c in calls if c.job_id == job.id])
        for job, title, text in rows
    ]


def summarize_turn(
    job: Job, title: str | None, question: str | None, steps: list[DecisionLog], calls: list[LogEvent]
) -> dict[str, Any]:
    """One turn for a list: what was asked, what ran, how long it took."""
    agents: list[str] = []
    tools: list[dict[str, Any]] = []
    for step in steps:
        d = step.decision
        kind = step_kind(d)
        if kind == "decision" and d.get("next_action") and d["next_action"] not in agents:
            agents.append(d["next_action"])
        elif kind == "tool":
            tools.append({"agent": d.get("agent"), "name": d.get("name"), "ok": bool(d.get("ok")), "latency_ms": step.latency_ms})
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
        "duration_ms": round((finished - job.created_at).total_seconds() * 1000) if finished else None,
        "agents": agents,
        "tools": tools,
        "ttft_ms": reply.get("ttft_ms"),
        "gen_per_sec": reply.get("gen_per_sec"),
    }

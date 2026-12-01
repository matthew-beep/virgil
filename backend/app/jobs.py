"""Jobs: work that runs independently of the request that started it.

A job's progress is one append-only log. Each watcher (one open stream) holds
only its position in that log: it sends everything from there to the end, then
sleeps until the job changes. See docs/specs/"Job Execution.md" §5.

A trigger (an endpoint now) creates the row with `create_job` inside its own
transaction, commits, then calls `start_job`, which runs the body as a detached
task under `_run`. No HTTP or chat code here. The only job type so far is a
chat reply (app/turns.py, started by app/api/chat.py).
"""

import asyncio
import contextlib
import logging
import time
import traceback
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app import models, monitor, request_context
from app.db import get_sessionmaker
from app.event_log import record_event
from app.events import error_event
from app.models import Conversation

logger = logging.getLogger("virgil.jobs")

# Text kinds: consecutive entries of one kind are sent as a single event.
JOINED = {"thinking", "token"}
# The events that end a job. Each is also its final `jobs.status`.
TERMINAL = {"done", "error", "cancelled"}
# Send a keepalive when a watcher has sent nothing for this long.
KEEPALIVE_S = 15
# A finished job stays in the registry this long, for late watchers.
GRACE_S = 30
# A job.error event keeps the end of its traceback, where the cause is.
TRACEBACK_CHARS = 4000

# What `watch()` yields: (event id, event). The id is the watcher's position
# after this event, sent so a reconnect can resume there; `None` for `end` and
# keepalives. Kept out of the event dict so payloads match app/events.py.
Watched = tuple[int | None, dict]


# eq=False: a job is compared by identity, never field by field (its log grows).
@dataclass(eq=False)
class Job:
    """One running or recently finished job, as its watchers see it.

    Written only by the job's own task (`publish`, `finish`, `mark_ended`) and
    read by any number of `watch()` calls. One event loop, so no locks.
    """

    id: UUID
    user_id: UUID
    conversation_id: UUID | None
    # The jobs row's type, e.g. "chat_reply".
    type: str
    # time.monotonic() when start_job made it: job events' durations count from here.
    created_at: float = field(default_factory=time.monotonic)
    # Every published event, in order. Never edited, only appended to.
    log: list[dict] = field(default_factory=list)
    # done / error / cancelled. Set once; the log is frozen after it.
    terminal: dict | None = None
    # The task is over, follow-up work (a chat's title) included.
    ended: bool = False
    # Set on every change, then replaced; watchers sleep on it. See `_wake`.
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    # Set by cancel(): a CancelledError now means the user stopped the job,
    # not that the backend is shutting down.
    cancel_requested: bool = False
    # _run has begun. Before that, a task.cancel() would end the task without
    # running any of its handlers, so cancel() only sets the flag above.
    started: bool = False

    def publish(self, event: dict) -> None:
        """Append one event and wake watchers."""
        if self.terminal is not None:
            # A watcher that has sent the terminal event never reads the log
            # again, so this entry would be silently lost.
            raise RuntimeError(f"publish after the terminal event: {event.get('type')}")
        self.log.append(event)
        self._wake()
        # After the check above: a step that raised never reaches the Monitor.
        if event["type"] in monitor.STEP_TYPES:
            monitor.publish(monitor.step_message(self, event))

    def finish(self, terminal: dict) -> None:
        """Set the terminal event (done, error or cancelled)."""
        if self.terminal is not None:
            raise RuntimeError("finish called twice")
        self.terminal = terminal
        self._wake()
        # _finish has already freed the conversation, so a sidebar that
        # refetches on this sees it idle.
        monitor.publish(monitor.step_message(self, terminal))
        monitor.publish(monitor.job_message(self, terminal["type"]))

    def mark_ended(self) -> None:
        """The task is over: watchers send `end` and stop."""
        self.ended = True
        self._wake()

    def _wake(self) -> None:
        # set() wakes everyone waiting on the current event. An Event stays set,
        # so a fresh one replaces it: the next wait sleeps until the next change.
        self.changed.set()
        self.changed = asyncio.Event()

    async def watch(self, after: int = 0) -> AsyncIterator[Watched]:
        """Everything from position `after` on, then live events, until `end`.

        The same loop serves a first connection (0), a reconnect (its last
        event id) and a viewer that joins mid-job. A disconnect just closes the
        generator; the job doesn't know who is watching.
        """
        while True:
            # Take the event before reading any state: a change after this line
            # sets this very event, so the wait below can't miss it.
            changed = self.changed

            if after < len(self.log):
                for event_id, event in join(self.log, after):
                    yield event_id, event
                after = len(self.log)

            # The terminal event's id is one past the log. A position at or
            # before the end of the log means it hasn't been sent yet.
            if self.terminal is not None and after <= len(self.log):
                yield len(self.log) + 1, self.terminal
                after = len(self.log) + 1

            if self.ended:
                yield None, {"type": "end"}
                return

            try:
                async with asyncio.timeout(KEEPALIVE_S):
                    await changed.wait()
            except TimeoutError:
                yield None, {"type": "ping"}


def join(log: list[dict], start: int) -> Iterator[Watched]:
    """Events for log[start:], with each run of one text kind merged into one.

    Each event's id is the position just past the last entry it covers, so a
    watcher resuming at that id gets exactly what came next. Other kinds (a
    `status`, later an agent's steps) pass through one per event.
    """
    i = start
    while i < len(log):
        kind = log[i].get("type")
        if kind in JOINED:
            j = i
            while j < len(log) and log[j].get("type") == kind:
                j += 1
            yield j, {"type": kind, "content": "".join(e["content"] for e in log[i:j])}
            i = j
        else:
            yield i + 1, log[i]
            i += 1


# Every job that's running or in its grace period. Also the strong reference to
# each job's task: the event loop keeps only weak ones.
_registry: dict[UUID, Job] = {}


def get_job(job_id: UUID) -> Job | None:
    return _registry.get(job_id)


class ConversationBusy(Exception):
    """The conversation already has a running job."""


async def create_job(
    session: AsyncSession, *, user_id: UUID, type: str, conversation_id: UUID | None
) -> UUID:
    """Insert the jobs row and claim the conversation. The caller commits.

    Runs in the caller's transaction, so the claim and the caller's own writes
    (a chat's question) land together or not at all. Raises ConversationBusy if
    another job holds the conversation.
    """
    row = models.Job(user_id=user_id, type=type, conversation_id=conversation_id)
    session.add(row)
    # INSERT now: the claim below needs the database-generated id.
    await session.flush()
    if conversation_id is not None:
        # Check and claim in one statement, so two requests can't both pass.
        claimed = await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id, Conversation.active_job_id.is_(None))
            .values(active_job_id=row.id)
        )
        if claimed.rowcount == 0:
            raise ConversationBusy
    return row.id


def start_job(
    job_id: UUID,
    *,
    type: str,
    user_id: UUID,
    conversation_id: UUID | None,
    body: AsyncIterator[dict],
    deadline_s: float,
) -> Job:
    """Run `body` as a detached task. Call after create_job's transaction commits.

    Before the commit, the task could finish and record its status before the
    row it updates exists.
    """
    job = Job(job_id, user_id, conversation_id, type)
    _registry[job.id] = job
    job.task = asyncio.create_task(_run(job, body, deadline_s))
    monitor.publish(monitor.job_message(job, "running"))
    return job


def monitor_replay(user_id: UUID) -> list[dict]:
    """What a new Monitor stream gets first: each of the user's running jobs
    and its steps so far (docs/specs/Monitor.md §8). Finished jobs sitting out
    their grace period aren't running."""
    out = []
    for job in _registry.values():
        if job.user_id != user_id or job.terminal is not None:
            continue
        out.append(monitor.job_message(job, "running"))
        out += [monitor.step_message(job, e, live=False) for e in job.log if e["type"] in monitor.STEP_TYPES]
    return out


async def cancel(job: Job, timeout_s: float = 5) -> None:
    """Stop a running job and wait (bounded) until it has recorded how it ended.

    A job that already sent its terminal event is left alone, even if its
    follow-up work (a chat's title) is still running.
    """
    if job.terminal is not None or job.task is None:
        return
    job.cancel_requested = True
    # Not started yet: _run sees the flag first thing and ends as cancelled.
    if job.started:
        job.task.cancel()
    # The same wake-up watchers sleep on; _finish sets the terminal event only
    # after the jobs row is written.
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(timeout_s):
            while job.terminal is None:
                await job.changed.wait()


async def _run(job: Job, body: AsyncIterator[dict], deadline_s: float) -> None:
    """Drain the body into the log and record how it ended. Never raises.

    A terminal event doesn't stop the loop: whatever the body does after it
    (a chat's title) runs as follow-up work, and `end` goes out when it's done.
    """
    # Set inside the task, so it tags only this job's log lines.
    request_context.job_id.set(job.id.hex)
    deadline = asyncio.timeout(deadline_s)
    try:
        job.started = True
        if job.cancel_requested:
            # Stopped before it began: end as cancelled without running the body.
            raise asyncio.CancelledError
        _record(job, "job.started", type=job.type, deadline_s=deadline_s)
        # aclosing: if this loop stops early, the body's own `finally` (a chat's
        # partial save) runs now rather than whenever the generator is collected.
        async with deadline, contextlib.aclosing(body):
            async for event in body:
                if event["type"] in TERMINAL:
                    await _finish(job, event)
                else:
                    job.publish(event)
        if job.terminal is None:
            await _finish(job, error_event("Something went wrong."), cause="no terminal event")
    except TimeoutError:
        # Only the deadline's own expiry; a TimeoutError raised inside the body
        # is just another failure.
        if deadline.expired():
            await _finish_if_running(job, error_event("This took too long and was stopped."), cause="deadline")
        else:
            logger.exception("job failed")
            await _finish_if_running(job, error_event("Something went wrong."), cause="crash", tb=_traceback())
    except asyncio.CancelledError:
        # The user's stop (cancel) or shutdown. The top of the task: nothing
        # above it to re-raise to.
        if job.cancel_requested:
            await _finish_if_running(job, {"type": "cancelled"}, cause="stopped")
        else:
            await _finish_if_running(job, error_event("The backend restarted."), cause="shutdown")
    except Exception:
        logger.exception("job failed")
        await _finish_if_running(job, error_event("Something went wrong."), cause="crash", tb=_traceback())
    finally:
        job.mark_ended()
        # Not a sleep in the task: the task ends now, and shutdown doesn't wait
        # on jobs that are only sitting out their grace period.
        asyncio.get_running_loop().call_later(GRACE_S, _registry.pop, job.id, None)


async def _finish(job: Job, terminal: dict, *, cause: str = "reported by the job", tb: str | None = None) -> None:
    """Record the final status and free the conversation, then tell watchers.

    In that order: a client that sends again on seeing `done` must not get a 409.

    `cause` says why an `error` ended the job, for its job.error event. The
    default is the body's own error event (a model error, a failed save): the
    body recorded the detail itself (app/turns.py).
    """
    status = terminal["type"]
    try:
        async with get_sessionmaker()() as session:
            await session.execute(
                update(models.Job)
                .where(models.Job.id == job.id)
                .values(status=terminal["type"], error=terminal.get("message"), finished_at=func.now())
            )
            if job.conversation_id is not None:
                # Only this job's own claim.
                await session.execute(
                    update(Conversation)
                    .where(Conversation.id == job.conversation_id, Conversation.active_job_id == job.id)
                    .values(active_job_id=None)
                )
            await session.commit()
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        # Watchers still get the result. The row stays `running` and the
        # conversation answers 409 until startup cleanup on the next restart.
        logger.exception("recording the job's final status failed")
        _record(job, "job.status_save_failed", "error", status=status, error=str(exc))
    else:
        # After the commit: the event never claims a status that wasn't saved.
        data: dict = {"duration_ms": round((time.monotonic() - job.created_at) * 1000)}
        if status == "error":
            data |= {"message": terminal.get("message"), "cause": cause}
            if tb:
                data["traceback"] = tb
        kind = {"done": "job.finished", "cancelled": "job.cancelled", "error": "job.error"}[status]
        _record(job, kind, "error" if status == "error" else "info", **data)
    job.finish(terminal)


async def _finish_if_running(job: Job, terminal: dict, *, cause: str, tb: str | None = None) -> None:
    # A failure after the terminal event (during follow-up work) changes nothing:
    # the job already ended the way its watchers were told.
    if job.terminal is None:
        await _finish(job, terminal, cause=cause, tb=tb)


def _record(job: Job, kind: str, level: str = "info", **data) -> None:
    # job_id is passed, not left to the contextvar: _run sets that only inside the task.
    record_event(kind, level, user_id=job.user_id, conversation_id=job.conversation_id, job_id=job.id, **data)


def _traceback() -> str:
    return traceback.format_exc()[-TRACEBACK_CHARS:]


async def fail_orphaned_jobs() -> None:
    """At startup: any job still `running` died with the previous process.

    No job runs in this process yet, so every claim is stale.
    """
    async with get_sessionmaker()() as session:
        failed = await session.execute(
            update(models.Job)
            .where(models.Job.status == "running")
            .values(status="error", error="The backend restarted.", finished_at=func.now())
            # Each job it changed, so each gets its own event.
            .returning(models.Job.id, models.Job.user_id, models.Job.conversation_id, models.Job.created_at)
        )
        orphans = failed.all()
        await session.execute(
            update(Conversation).where(Conversation.active_job_id.is_not(None)).values(active_job_id=None)
        )
        await session.commit()
    # One per job, under its own ids, so the job's timeline (?job_id=…) ends here
    # instead of just stopping where the old process died.
    for job_id, user_id, conversation_id, created_at in orphans:
        record_event(
            "job.orphaned",
            "error",
            user_id=user_id,
            conversation_id=conversation_id,
            job_id=job_id,
            message="The backend restarted.",
            # The in-memory start time died with the process; the row's is all that's left.
            started_at=created_at,
        )


async def shutdown(timeout_s: float = 5) -> None:
    """Cancel running jobs and give them a moment to record how they ended.

    Anything still unfinished after the timeout is caught by fail_orphaned_jobs
    on the next start.
    """
    tasks = [j.task for j in _registry.values() if j.task is not None and not j.task.done()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=timeout_s)

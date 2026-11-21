"""Event log: a durable record of what happens in each chat turn.

`record_event` is called where something happens. It never waits and never
raises: it puts the row on an in-memory queue and returns. One writer task,
started and shut down in main.py's lifespan, inserts whatever has queued up in
its own session, separate from the caller's transaction.

A diagnostic record, not a source of truth: a write that fails is logged and
dropped. See docs/specs/"Event Log.md".
"""

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime

from app import monitor, request_context
from app.db import get_sessionmaker
from app.models import LogEvent
from app.schemas import EventOut

logger = logging.getLogger("virgil.events")

LEVELS = {"info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}
# A write that takes longer than this (no free connection, an unreachable or
# hung server) is dropped, so the queue can't pile up behind it.
WRITE_TIMEOUT_S = 5
# How long shutdown waits for the queue to be written out.
SHUTDOWN_TIMEOUT_S = 5

# Set by start(), so the queue belongs to the running event loop. None before
# startup and after shutdown: events then only reach the terminal.
_queue: asyncio.Queue[LogEvent | None] | None = None
_writer: asyncio.Task | None = None


def record_event(
    kind: str,
    level: str = "info",
    *,
    user_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    **data,
) -> None:
    """Record that `kind` happened. Never raises, never waits.

    `request_id` comes from the contextvars, and so do `job_id` (inside a job)
    and `user_id` (once auth has run) when not passed. Everything in `data` is
    the event's own fields (spec §4).
    """
    try:
        # Through JSON now, so a value Postgres can't store (a UUID, a datetime)
        # becomes a string here instead of failing its whole batch later.
        data = json.loads(json.dumps(data, default=str))
        if job_id is None and (jid := request_context.job_id.get()):
            job_id = uuid.UUID(jid)
        if user_id is None:
            user_id = request_context.user_id.get()
        row = LogEvent(
            # uuid7: time-ordered, and known now rather than at insert.
            id=uuid.uuid7(),
            at=datetime.now(UTC),
            kind=kind,
            level=level,
            user_id=user_id,
            conversation_id=conversation_id,
            job_id=job_id,
            request_id=request_context.request_id.get(),
            data=data,
        )
        # The same story in the terminal. An unknown level raises here, into the except.
        logger.log(LEVELS[level], "%s %s", kind, json.dumps(data) if data else "")
        if _queue is not None:
            _queue.put_nowait(row)
        # Live to open Monitor pages, in GET /api/events' shape. Not buffered:
        # history is the table (docs/specs/Monitor.md §7).
        monitor.publish({"type": "event", **EventOut.model_validate(row).model_dump(mode="json")})
    except Exception:
        logger.exception("recording %s failed", kind)


def start() -> None:
    """Start the writer. Called from the lifespan before anything records."""
    global _queue, _writer
    _queue = asyncio.Queue()
    _writer = asyncio.create_task(_run_writer(_queue))


async def shutdown() -> None:
    """Write whatever is queued, then end the writer.

    Called from the lifespan after jobs.shutdown(), so cancelled jobs' last
    events are already queued, and before the engine is disposed, so the
    writer still has a connection to write them with.
    """
    global _queue, _writer
    if _queue is None or _writer is None:
        return
    queue, writer = _queue, _writer
    # Detach first: anything recorded from here on only reaches the terminal,
    # rather than landing behind the stop marker where nothing would read it.
    _queue = _writer = None
    queue.put_nowait(None)
    # Not writer.cancel(): that could interrupt an insert and lose its batch.
    done, _ = await asyncio.wait({writer}, timeout=SHUTDOWN_TIMEOUT_S)
    if not done:
        writer.cancel()
        logger.warning("event writer didn't finish in %ss; ~%d event(s) lost", SHUTDOWN_TIMEOUT_S, queue.qsize())


async def _run_writer(queue: asyncio.Queue[LogEvent | None]) -> None:
    """Wait for an event, take everything else already queued, write it in one
    insert. Rows land in the order recorded: one queue, one writer."""
    while True:
        batch = [await queue.get()]
        while not queue.empty():
            batch.append(queue.get_nowait())
        # None is shutdown()'s stop marker. Always last: shutdown() detaches the queue first.
        rows = [row for row in batch if row is not None]
        if rows:
            await _write(rows)
        if len(rows) < len(batch):
            return


async def _write(rows: list[LogEvent]) -> None:
    try:
        # Covers waiting for a pooled connection as well as the insert itself.
        async with asyncio.timeout(WRITE_TIMEOUT_S):
            async with get_sessionmaker()() as session:
                session.add_all(rows)
                await session.commit()
    except Exception:
        # Never retried, and never raised: an exception escaping here would end
        # the writer, and every later event would pile up unwritten.
        logger.exception("dropped %d event(s): writing them failed", len(rows))

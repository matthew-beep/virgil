"""The Monitor's hub: everything the backend does, fanned out live to open pages.

`publish` hands a message to every open stream that asked for its topic and
may see it. Each stream (`subscribe`) has its own bounded queue, normally
empty: its SSE response takes each message straight out. A stream that stops
reading loses messages (counted, then reported as one `gap`), never slowing
the caller or the other streams.

Messages, by `type` (the topic):
  log    one server log line (MonitorHandler, below); the last 1,000 are buffered
  event  an event-log row as it's recorded (step 2)
  step   a job's decision, tool call or end, never its tokens (step 2)
  job    a job started or finished, for the sidebar (step 2)

In memory, so it works because the backend is one process, like the job
stream. Best-effort, like events: nothing here changes what a turn does or
saves, and a turn never waits on it. See docs/specs/Monitor.md.
"""

import asyncio
import logging
import signal
import threading
import traceback
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app import request_context

TOPICS = frozenset({"log", "event", "step", "job"})
# Lines replayed to each new stream, so an idle page still shows recent ones.
BUFFER_LINES = 1000
# Per stream. A reading stream holds 0 or 1; this only fills for a stalled tab.
QUEUE_MAX = 1000
# A comment line this often, so nothing between here and the browser decides
# the connection is idle and closes it.
PING_S = 15
# A line keeps the end of its traceback, where the cause is (as http.error).
TRACEBACK_CHARS = 4000

PING: dict = {"type": "ping"}
# Put on every queue by shutdown(): its stream ends. Never sent.
_STOP: dict = {"type": "_stop"}


@dataclass(eq=False)
class Subscriber:
    """One open stream: whose it is, what it asked for, and its queue."""

    user_id: UUID
    is_admin: bool
    topics: frozenset[str]
    queue: asyncio.Queue[dict] = field(default_factory=lambda: asyncio.Queue(QUEUE_MAX))
    # Messages lost since the last one that got through; sent as `gap` first.
    dropped: int = 0


# Set by start(): the loop the queues belong to, and its thread. None before
# startup and after shutdown: publish() then does nothing.
_loop: asyncio.AbstractEventLoop | None = None
_loop_thread: int | None = None
_subscribers: set[Subscriber] = set()
_buffer: deque[dict] = deque(maxlen=BUFFER_LINES)
# The handlers start() replaced, put back by shutdown().
_wrapped_signals: dict[int, Any] = {}


def publish(message: dict) -> None:
    """Hand `message` to every stream that may see it. Never raises, never
    waits, safe from any thread.

    Never logs either: a log line would come straight back here.
    """
    try:
        loop = _loop
        if loop is None:
            return
        if threading.get_ident() == _loop_thread:
            _deliver(message)
        else:
            # Queues and the buffer are only touched on the loop.
            loop.call_soon_threadsafe(_deliver, message)
    except Exception:
        # The loop closed under a thread's call, or a bug: drop the message.
        pass


def _deliver(message: dict) -> None:
    if message["type"] == "log":
        _buffer.append(message)
    for sub in _subscribers:
        if message["type"] in sub.topics and _allowed(sub, message):
            _put(sub, message)


def _allowed(sub: Subscriber, message: dict) -> bool:
    """Who sees what (spec §5, Users §4)."""
    if message["type"] == "log":
        # The whole server's lines, belonging to no one.
        return sub.is_admin
    owner = message.get("user_id")
    if owner is None:
        # An event with no owner, as include_unowned.
        return sub.is_admin
    return str(owner) == str(sub.user_id)


def _put(sub: Subscriber, message: dict) -> None:
    queue = sub.queue
    if sub.dropped:
        # Room for the gap and the message, or this one is lost too.
        if queue.maxsize - queue.qsize() < 2:
            sub.dropped += 1
            return
        queue.put_nowait({"type": "gap", "dropped": sub.dropped})
        sub.dropped = 0
    elif queue.full():
        sub.dropped += 1
        return
    queue.put_nowait(message)


async def subscribe(user_id: UUID, *, is_admin: bool, topics: frozenset[str]) -> AsyncIterator[dict]:
    """The replay for `topics`, then each live message, then pings while quiet.

    Runs until the client disconnects (the generator is closed) or shutdown().
    Registering and taking the replay happen with no await between, so every
    message lands in exactly one of them.
    """
    sub = Subscriber(user_id, is_admin, topics)
    _subscribers.add(sub)
    try:
        for message in _replay(sub):
            yield message
        while True:
            try:
                async with asyncio.timeout(PING_S):
                    message = await sub.queue.get()
            except TimeoutError:
                message = PING
            if message is _STOP:
                return
            yield message
    finally:
        _subscribers.discard(sub)


def _replay(sub: Subscriber) -> list[dict]:
    """What a new stream gets first. Running jobs and their steps: step 2."""
    if "log" in sub.topics and sub.is_admin:
        return list(_buffer)
    return []


def start(*, wrap_signals: bool = True) -> None:
    """Start the hub. Called first in the lifespan, so startup's own lines reach it.

    With `wrap_signals`, Ctrl+C and SIGTERM end every open stream before
    uvicorn's own handler runs (spec §12): uvicorn waits for open responses
    before the lifespan shutdown, and these never end on their own. Without
    this, the first Ctrl+C hangs and the second skips the shutdown, losing the
    events still queued for Postgres.
    """
    global _loop, _loop_thread
    _loop = asyncio.get_running_loop()
    _loop_thread = threading.get_ident()
    if wrap_signals and threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous = signal.getsignal(sig)
            if callable(previous):
                _wrapped_signals[sig] = previous
                signal.signal(sig, _signal_handler(previous))


def _signal_handler(previous):
    def handle(signum, frame):
        # A signal handler can run between any two lines on the loop's thread,
        # so the queues are touched from the loop's next turn, not here.
        loop = _loop
        if loop is not None:
            loop.call_soon_threadsafe(_stop_all)
        previous(signum, frame)

    return handle


def _stop_all() -> None:
    for sub in list(_subscribers):
        if sub.queue.full():
            # Make room: the stream is ending, what it hasn't read doesn't matter.
            sub.queue.get_nowait()
        sub.queue.put_nowait(_STOP)


def shutdown() -> None:
    """End every open stream and detach. Called last in the lifespan."""
    global _loop, _loop_thread
    _stop_all()
    for sig, previous in _wrapped_signals.items():
        signal.signal(sig, previous)
    _wrapped_signals.clear()
    _loop = _loop_thread = None


class MonitorHandler(logging.Handler):
    """Each log record becomes a `log` message (spec §6). Added to the root
    logger and uvicorn's by setup_logging(), at INFO like the terminal."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            exc = None
            if record.exc_info and record.exc_info[0] is not None:
                exc = "".join(traceback.format_exception(*record.exc_info))[-TRACEBACK_CHARS:]
            publish(
                {
                    "type": "log",
                    "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
                    "level": record.levelname,
                    "logger": record.name,
                    # As ContextFilter reads them. A line from another thread has neither.
                    "request_id": request_context.request_id.get(),
                    "job_id": request_context.job_id.get(),
                    "message": record.getMessage(),
                    "exc": exc,
                }
            )
        except Exception:
            self.handleError(record)

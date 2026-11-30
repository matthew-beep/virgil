"""The Monitor's hub: everything the backend does, fanned out live to open pages.

`publish` hands a message to every open stream that asked for its topic and
may see it. Each stream (`subscribe`) has its own bounded queue, normally
empty: its SSE response takes each message straight out. A stream that stops
reading loses messages (counted, then reported as one `gap`), never slowing
the caller or the other streams.

Messages, by `type` (the topic):
  log    one server log line (MonitorHandler, below); the last 1,000 are buffered
  event  an event-log row as it's recorded (record_event)
  step   a job's decision, tool call or end, never its tokens (Job.publish / finish)
  job    a job started or finished, for the sidebar (start_job, Job.finish)

In memory, so it works because the backend is one process, like the job
stream. Best-effort, like events: nothing here changes what a turn does or
saves, and a turn never waits on it. See docs/specs/Monitor.md.
"""

import asyncio
import atexit
import json
import logging
import queue
import signal
import threading
import traceback
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from logging.handlers import QueueListener, TimedRotatingFileHandler
from pathlib import Path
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

# A job's events that reach the hub as `step` (spec §8). Never `token` or
# `thinking`: the reply itself, many a second, for the job's own stream only.
STEP_TYPES = frozenset({"status", "decision", "agent_decision", "tool_call", "done", "error", "cancelled"})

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


async def subscribe(
    user_id: UUID,
    *,
    is_admin: bool,
    topics: frozenset[str],
    replay: Callable[[], list[dict]] | None = None,
) -> AsyncIterator[dict]:
    """The replay for `topics`, then each live message, then pings while quiet.

    `replay` gives the messages of what's already running (the user's running
    jobs and their steps, from the job registry): passed in, so this module
    never imports jobs. Filtered like live messages.

    Runs until the client disconnects (the generator is closed) or shutdown().
    Registering and taking the replay happen with no await between, so every
    message lands in exactly one of them.

    Marks its task as a monitor stream's (request_context.monitor_stream), so
    what's logged while sending stays off the live streams. After each message
    it gives the loop a turn, even with more queued: sending to a closed
    socket doesn't raise, and the disconnect is only noticed on a turn.
    """
    request_context.monitor_stream.set(True)
    sub = Subscriber(user_id, is_admin, topics)
    _subscribers.add(sub)
    try:
        for message in _replay(sub, replay):
            yield message
            await asyncio.sleep(0)
        while True:
            try:
                async with asyncio.timeout(PING_S):
                    message = await sub.queue.get()
            except TimeoutError:
                message = PING
            if message is _STOP:
                return
            yield message
            await asyncio.sleep(0)
    finally:
        _subscribers.discard(sub)


def _replay(sub: Subscriber, replay: Callable[[], list[dict]] | None) -> list[dict]:
    """What a new stream gets first: the buffered lines, then what's running."""
    out = list(_buffer) if "log" in sub.topics and sub.is_admin else []
    if replay is not None:
        out += [m for m in replay() if m["type"] in sub.topics and _allowed(sub, m)]
    return out


def step_message(job: Any, event: dict, *, live: bool = True) -> dict:
    """A job's event as a `step` (spec §8), trimmed: a tool's result and an
    agent's excerpts stay in the trace and the timeline. `at` is when it was
    published; None when replayed from the job's log, which keeps no times."""
    trimmed = dict(event)
    if trimmed["type"] == "tool_call":
        trimmed["result"] = None
    elif trimmed["type"] == "agent_decision" and "excerpts" in trimmed.get("decision", {}):
        trimmed["decision"] = {k: v for k, v in trimmed["decision"].items() if k != "excerpts"}
    return {
        "type": "step",
        "at": _now() if live else None,
        **_job_ids(job),
        "event": trimmed,
    }


def job_message(job: Any, status: str) -> dict:
    """A job started (`running`) or ended (`done` / `error` / `cancelled`), for
    the sidebar and the dashboard's "what's running" (spec §8)."""
    return {
        "type": "job",
        "at": _now(),
        **_job_ids(job),
        "job_type": job.type,
        "status": status,
        # Job Execution §14's one-line state, once jobs keep one.
        "progress": None,
    }


def _job_ids(job: Any) -> dict:
    # Strings: the messages go through json.dumps as they are.
    return {
        "job_id": str(job.id),
        "user_id": str(job.user_id),
        "conversation_id": str(job.conversation_id) if job.conversation_id else None,
    }


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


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


# ---- The log file (spec §6) ----

LOG_FILE = "server.jsonl"
# Days of rotated files kept beside today's.
LOG_DAYS = 7

# Set by open_log_file(): where the file is, and the queue its writer thread reads.
_log_dir: Path | None = None
_file_queue: queue.SimpleQueue | None = None
_file_listener: QueueListener | None = None


def open_log_file(log_dir: Path) -> None:
    """Append every line to log_dir/server.jsonl as one JSON object, rotated at
    midnight UTC (the old one becomes server.jsonl.YYYY-MM-DD) and kept 7 days.

    Called by setup_logging() at import, before the event loop exists, so
    startup's lines are kept too. Writes happen on a thread of their own: a
    line is queued where it's logged and returns at once.
    """
    global _log_dir, _file_queue, _file_listener
    if _file_listener is not None:
        return
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = TimedRotatingFileHandler(
        log_dir / LOG_FILE, when="midnight", backupCount=LOG_DAYS, utc=True, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    _file_queue = queue.SimpleQueue()
    _file_listener = QueueListener(_file_queue, handler)
    _file_listener.start()
    _log_dir = log_dir
    # Write out what's queued when the process ends.
    atexit.register(close_log_file)


def close_log_file() -> None:
    global _log_dir, _file_queue, _file_listener
    if _file_listener is not None:
        _file_listener.stop()
        for handler in _file_listener.handlers:
            handler.close()
    _log_dir = _file_queue = _file_listener = None


def log_dir() -> Path | None:
    """Where the file is, or None when there isn't one (no LOG_DIR)."""
    return _log_dir


def _write_line(message: dict) -> None:
    file_queue = _file_queue
    if file_queue is not None:
        # The listener's handler formats a record's message: the line, as JSON.
        record = logging.makeLogRecord({"msg": json.dumps(message, default=str), "levelno": logging.INFO})
        file_queue.put_nowait(record)


class MonitorHandler(logging.Handler):
    """Each log record becomes a `log` message (spec §6): live to open streams
    and into the log file. Added to the root logger and uvicorn's by
    setup_logging(), at INFO like the terminal.

    A line logged while sending to a monitor stream goes to the file only: live,
    it would land on that stream's own queue, and a send to a closed socket
    logs a warning each time, so the stream would never run out of messages.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            exc = None
            if record.exc_info and record.exc_info[0] is not None:
                exc = "".join(traceback.format_exception(*record.exc_info))[-TRACEBACK_CHARS:]
            message = {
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
            _write_line(message)
            if not request_context.monitor_stream.get():
                publish(message)
        except Exception:
            self.handleError(record)

"""Per-request context: an id for every request, carried into every log line.

The middleware gives each HTTP request a `request_id` and records the client's
IP. Both live in contextvars: values scoped to the task handling the request.
uvicorn runs every request in its own task with an empty context, so nothing
leaks between requests. A job started with `asyncio.create_task` copies the
context, so its log lines keep the id of the request that created it.

The ids show up in log lines, the X-Request-ID response header, and every
event-log row (app/event_log.py). Audit rows (Phase 6) will read the same
contextvars. See docs/specs/"Job Execution.md" §9.
"""

import json
import logging
import time
import traceback
from contextvars import ContextVar
from uuid import UUID, uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)
# Set by the job wrapper (1b step 2), inside the job's own task.
job_id: ContextVar[str | None] = ContextVar("job_id", default=None)
# Set by the current_user_id dependency (app/auth.py) once it runs. The endpoint
# runs in the middleware's own task, so the middleware sees it afterwards, and a
# job started from the request copies it. None before auth runs.
user_id: ContextVar[UUID | None] = ContextVar("user_id", default=None)
# Set by run_turn (app/turns.py), in the reply job's task, so a tool can tell
# which conversation it's answering for. Tools that read the conversation's own
# data (look_at_image) take their scope from here and from user_id, never from
# their arguments. None outside a turn.
conversation_id: ContextVar[UUID | None] = ContextVar("conversation_id", default=None)
# Set by monitor.subscribe, in the task that reads and sends a monitor stream.
# Lines logged there, such as asyncio's warning for a send to a closed socket,
# never go back to the live streams: they'd feed the stream that caused them
# (docs/specs/Monitor.md §6).
monitor_stream: ContextVar[bool] = ContextVar("monitor_stream", default=False)

logger = logging.getLogger("virgil.http")

# An http.error event keeps the end of the traceback, where the cause is.
TRACEBACK_CHARS = 4000
# Logged at DEBUG so they don't drown the rest: health is polled by the frontend
# every 15s; the monitor stream's line would be logged each time a page closes
# one, and would show up in the very stream it describes.
QUIET_PATHS = {"/api/health", "/api/monitor/stream"}


class RequestContextMiddleware:
    """Pure ASGI rather than BaseHTTPMiddleware, which runs the endpoint in a
    separate task and buffers streaming responses through memory streams."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        rid = uuid4().hex
        request_id.set(rid)
        client = scope.get("client")
        client_ip.set(client[0] if client else None)
        start = time.perf_counter()
        status: int | None = None
        error: str | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", []), (b"x-request-id", rid.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            error = traceback.format_exc()[-TRACEBACK_CHARS:]
            # Starlette's own 500 handler sits outside user middleware, so without
            # this a crash would get no X-Request-ID and an untagged traceback.
            if status is not None:
                # Mid-stream: the status is already sent; let uvicorn close it.
                # Logged here too, since uvicorn's traceback has no request tag.
                logger.exception("error after response started")
                raise
            logger.exception("unhandled error")
            await _send_500(send_with_id, rid)
        finally:
            _log_access(scope, status, start, error)


async def _send_500(send: Send, rid: str) -> None:
    body = json.dumps({"detail": "Internal Server Error", "request_id": rid}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 500,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _log_access(scope: Scope, status: int | None, start: float, error: str | None) -> None:
    # Runs once the response is finished, so a stream's line shows its full duration.
    # status is None if the client went away before any response was sent. A stream
    # that fails partway still logs the 200 it started with.
    level = logging.DEBUG if scope["path"] in QUIET_PATHS else logging.INFO
    ms = int((time.perf_counter() - start) * 1000)
    logger.log(
        level, "%s %s %s %dms %s", scope["method"], scope["path"], status or "-", ms, client_ip.get() or "-"
    )
    # Only server errors: a 4xx is recorded by its handler where it's worth
    # keeping (chat.rejected), and the rest are the client's mistake.
    if error or (status is not None and status >= 500):
        # Imported here: event_log imports this module for the contextvars.
        from app.event_log import record_event

        data = {"method": scope["method"], "path": scope["path"], "status": status, "ms": ms}
        if error:
            data["traceback"] = error
        record_event("http.error", "error", **data)


class ContextFilter(logging.Filter):
    """Adds `ctx` to every record: " [req=3f2a91c0 job=9c1e44b2]", or "" outside a request."""

    def filter(self, record: logging.LogRecord) -> bool:
        parts = []
        if rid := request_id.get():
            parts.append(f"req={rid[:8]}")
        if jid := job_id.get():
            parts.append(f"job={jid[:8]}")
        record.ctx = f" [{' '.join(parts)}]" if parts else ""
        return True


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(name)s%(ctx)s  %(message)s")
    # On the handler, not a logger: a logger's filters don't run for records
    # from its child loggers, a handler's run for everything it prints.
    for handler in logging.getLogger().handlers:
        handler.addFilter(ContextFilter())
    # Replaced by our own access line above, which carries the request id.
    logging.getLogger("uvicorn.access").disabled = True

    # The same lines, live in the browser and in a file a day (docs/specs/
    # Monitor.md §6). Imported here: app.monitor imports this module for the
    # contextvars.
    from app.config import REPO_ROOT, get_settings
    from app.monitor import MonitorHandler, open_log_file

    if log_dir := get_settings().log_dir:
        open_log_file(REPO_ROOT / log_dir)
    monitor_handler = MonitorHandler(logging.INFO)
    logging.getLogger().addHandler(monitor_handler)
    # uvicorn's config stops its lines at its own logger (propagate: False).
    uvicorn_logger = logging.getLogger("uvicorn")
    if not uvicorn_logger.propagate:
        uvicorn_logger.addHandler(monitor_handler)

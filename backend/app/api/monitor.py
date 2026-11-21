"""/api/monitor — the backend, live: server lines, events, steps and jobs as SSE.

GET /stream?topics=log,event,step,job: the replay for those topics, then each
new message as it happens. Each page subscribes to what it shows: the sidebar
to `job`, the Home dashboard to all four. See docs/specs/Monitor.md §4, §11.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app import jobs, monitor
from app.auth import CurrentUserId
from app.events import emit_sse

router = APIRouter(prefix="/monitor", tags=["monitor"])


def parse_topics(topics: str) -> frozenset[str]:
    names = frozenset(t.strip() for t in topics.split(",") if t.strip())
    if not names or not names <= monitor.TOPICS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"topics: a comma-separated list of {', '.join(sorted(monitor.TOPICS))}",
        )
    return names


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Monitor messages as SSE"}},
)
async def stream_monitor(
    user_id: CurrentUserId,
    topics: Annotated[str, Query(description="Comma-separated: log, event, step, job")],
) -> StreamingResponse:
    messages = monitor.subscribe(
        user_id,
        # No roles until Users §4 is built: the one user is the admin.
        is_admin=True,
        topics=parse_topics(topics),
        # The user's running jobs and their steps so far, so a page opened
        # mid-reply catches up.
        replay=lambda: jobs.monitor_replay(user_id),
    )
    return StreamingResponse(
        # No ids: a reconnect gets the replay again (spec §11).
        (emit_sse(None, message) async for message in messages),
        media_type="text/event-stream",
        # Keep proxies from buffering the stream into one lump.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

"""POST /api/chat — send a message and stream the reply as NDJSON events.

Omit conversation_id to start a new conversation. HTTP only: the turn itself
(saving, streaming, titles) lives in app/turns.py and runs as a job. Errors
found before the stream starts are real statuses (404, 409, 422); after that,
they're `error` events.

Until the job stream endpoint lands (roadmap 1b step 3), this response watches
the job it just started and relays its events, so the frontend is unchanged.
Closing it stops only the relay: the job runs on and saves the reply.
"""

from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.auth import CurrentUserId
from app.config import get_settings
from app.events import emit
from app.jobs import ConversationBusy, Job, start_job
from app.schemas import ChatRequest
from app.turns import run_turn, start_turn

router = APIRouter(tags=["chat"])


@router.post(
    "/chat",
    responses={
        404: {"description": "conversation_id not found, or not yours"},
        409: {"description": "This conversation already has a reply running"},
    },
)
async def chat(body: ChatRequest, user_id: CurrentUserId) -> StreamingResponse:
    try:
        turn = await start_turn(body, user_id)
    except ConversationBusy:
        raise HTTPException(status.HTTP_409_CONFLICT, "A reply is already running in this conversation") from None
    job = start_job(
        turn.job_id,
        user_id=user_id,
        conversation_id=turn.conversation_id,
        body=run_turn(turn),
        deadline_s=get_settings().job_deadline_s,
    )
    return StreamingResponse(
        _ndjson(job),
        media_type="application/x-ndjson",
        # Keep proxies from buffering the stream into one lump.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _ndjson(job: Job) -> AsyncIterator[str]:
    # The 1a protocol: no ids, no keepalives, and the close itself stands for `end`.
    async for _, event in job.watch():
        if event["type"] not in ("ping", "end"):
            yield emit(event)

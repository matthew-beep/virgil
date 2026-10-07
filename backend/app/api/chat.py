"""POST /api/chat — send a message and stream the reply as NDJSON events.

Omit conversation_id to start a new conversation. HTTP only: the turn itself
(saving, streaming, titles) lives in app/turns.py. Errors found before the
stream starts are real statuses (404, 422); after that, they're `error` events.
"""

from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.auth import CurrentUserId
from app.events import emit
from app.schemas import ChatRequest
from app.turns import Turn, run_turn, start_turn

router = APIRouter(tags=["chat"])


@router.post("/chat", responses={404: {"description": "conversation_id not found, or not yours"}})
async def chat(body: ChatRequest, user_id: CurrentUserId) -> StreamingResponse:
    turn = await start_turn(body, user_id)
    return StreamingResponse(
        _ndjson(turn),
        media_type="application/x-ndjson",
        # Keep proxies from buffering the stream into one lump.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _ndjson(turn: Turn) -> AsyncIterator[str]:
    async for event in run_turn(turn):
        yield emit(event)

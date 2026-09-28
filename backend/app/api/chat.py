"""POST /chat — stream a reply from the model as NDJSON events.

Stateless for now: the client sends the whole conversation every time. Once
Postgres is in, this takes a conversation_id and loads history server-side.
The `llm.stream_chat` call below is the seam that later becomes the orchestrator.
"""

import logging
from collections.abc import AsyncIterator
from typing import Literal

import openai
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import llm
from app.events import emit, error_event

logger = logging.getLogger("virgil.chat")

router = APIRouter()

# Lives server-side so behavior isn't set by whatever the browser sends.
SYSTEM_PROMPT = "You are Virgil, a helpful assistant for a homelab. Be concise and direct."


class ChatMessage(BaseModel):
    # No "system" role from clients — the backend owns the system prompt.
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    think: bool = False


@router.post("/chat")
async def chat(body: ChatRequest) -> StreamingResponse:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *(m.model_dump() for m in body.messages),
    ]
    return StreamingResponse(
        _stream(messages, body.think),
        media_type="application/x-ndjson",
        # Keep proxies from buffering the stream into one lump.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _stream(messages: list[dict], think: bool) -> AsyncIterator[str]:
    """Relay events from the model, turning failures into a final `error` event.

    The HTTP status is already 200 once streaming starts, so errors have to travel
    in-band — the client should treat `error` as terminal, like `done`.
    """
    try:
        async for event in llm.stream_chat(messages, think):
            if event["type"] == "done":
                logger.info(
                    "chat done: finish=%s ttft=%sms total=%sms ctx=%s/%s gen=%s tok @ %s tok/s think=%s",
                    event.get("finish_reason"),
                    event.get("ttft_ms"),
                    event.get("total_ms"),
                    event.get("ctx_used"),
                    event.get("ctx_max"),
                    event.get("gen_tokens"),
                    event.get("gen_per_sec"),
                    think,
                )
            yield emit(event)

    # Order matters: APITimeoutError is a subclass of APIConnectionError, and both
    # (plus APIStatusError) are subclasses of APIError.
    except openai.APITimeoutError:
        logger.warning("llm timed out")
        yield emit(error_event("The model server timed out."))
    except openai.APIConnectionError as exc:
        logger.warning("llm unreachable: %s", exc)
        yield emit(error_event("Can't reach the model server. Is llama-server running on central?"))
    except openai.APIStatusError as exc:
        # Non-2xx before streaming started — e.g. 400 when the conversation is
        # larger than the context window, or 401 once --api-key is set and ours is wrong.
        # exc.message is the SDK's "Error code: 400 - {...}" wrapper; llama-server's
        # own readable message is in the parsed body when there is one.
        detail = exc.body.get("message") if isinstance(exc.body, dict) else None
        logger.warning("llm HTTP %s: %s", exc.status_code, exc.message)
        yield emit(error_event(f"Model server error ({exc.status_code}): {detail or exc.message}"))
    except openai.APIError as exc:
        # An error the server reported mid-stream.
        logger.warning("llm stream error: %s", exc)
        yield emit(error_event(f"Model server error: {exc.message}"))

"""POST /api/playground — generate one self-contained file of code, saving nothing.

A test bench for code generation: the prompt goes straight to the model with its
own system prompt, and the reply streams back as SSE (`thinking` / `token`, then
`done` or `error`, then `end`). No conversation, no job, no database: closing the
stream stops the model, and refreshing the page forgets it.
"""

import logging
from collections.abc import AsyncIterator

import httpx
import openai
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import llm
from app.auth import CurrentUserId
from app.events import emit_sse, error_event

logger = logging.getLogger("virgil.playground")

router = APIRouter(tags=["playground"])

# The page works out what it got from the fence tag, so the model picks the kind.
PLAYGROUND_PROMPT = (
    "You write one complete, self-contained file. Reply with a single fenced code "
    "block and nothing else: no explanation before or after it.\n"
    "- A page or anything that needs no framework: ```html, a full HTML document "
    "with inline <style> and <script>, no external files.\n"
    "- A React component or app: ```jsx, with `export default function App()`. "
    "Import only from 'react'. Style it inline.\n"
    "- A graphic: ```svg.\n"
    "- A document: ```markdown.\n"
    "Make it work on the first try: no placeholders, no TODOs, no '...'."
)


class PlaygroundRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)
    think: bool = False


@router.post(
    "/playground",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "The reply's events as SSE"}},
)
async def playground(body: PlaygroundRequest, user_id: CurrentUserId) -> StreamingResponse:
    return StreamingResponse(_events(body), media_type="text/event-stream")


async def _events(body: PlaygroundRequest) -> AsyncIterator[str]:
    messages = [
        {"role": "system", "content": PLAYGROUND_PROMPT},
        {"role": "user", "content": body.prompt},
    ]
    try:
        # A client that disconnects cancels this generator, and stream_chat's
        # `async with` then closes the model's stream too.
        async for event in llm.stream_chat(messages, body.think):
            yield emit_sse(None, event)
    except (openai.APIError, httpx.HTTPError) as exc:
        logger.warning("playground generation failed: %s", exc)
        yield emit_sse(None, error_event(_describe(exc)))
    yield emit_sse(None, {"type": "end"})


def _describe(exc: Exception) -> str:
    if isinstance(exc, openai.APITimeoutError):
        return "The model server timed out."
    if isinstance(exc, (openai.APIConnectionError, httpx.HTTPError)):
        return "Can't reach the model server."
    if isinstance(exc, openai.APIStatusError):
        detail = exc.body.get("message") if isinstance(exc.body, dict) else None
        return f"Model server error ({exc.status_code}): {detail or exc.message}"
    return f"Model server error: {exc}"

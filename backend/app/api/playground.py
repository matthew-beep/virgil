"""POST /api/playground — build, change or fix a small frontend app.

Stateless: the frontend holds `files: dict[str, str]` in React state and sends
it along on follow-up prompts or runtime Fix requests. The pipeline
(app/agents/playground_pipeline.py) runs generate -> build -> run -> repair and
streams its events (`thinking`, `code_delta`, `step`, `file_sync`, `summary`,
`done` or `error`, then `end`).
"""

import logging
from collections.abc import AsyncIterator

import httpx
import openai
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents.playground_pipeline import run_playground
from app.auth import CurrentUserId
from app.events import emit_sse, error_event

logger = logging.getLogger("virgil.playground")

router = APIRouter(tags=["playground"])


class PlaygroundRequest(BaseModel):
    prompt: str = Field(default="", max_length=20_000)
    think: bool = False
    # Existing virtual files for follow-up edits or runtime error fixes.
    files: dict[str, str] = Field(default_factory=dict)
    # Runtime error reported from the preview iframe (triggers a surgical fix turn).
    fix_error: str | None = Field(default=None, max_length=5_000)


@router.post(
    "/playground",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "The agent's events as SSE"}},
)
async def playground(body: PlaygroundRequest, user_id: CurrentUserId) -> StreamingResponse:
    return StreamingResponse(_events(body), media_type="text/event-stream")


async def _events(body: PlaygroundRequest) -> AsyncIterator[str]:
    if not body.prompt.strip() and not body.fix_error:
        yield emit_sse(None, error_event("Provide a prompt or an error to fix."))
        yield emit_sse(None, {"type": "end"})
        return
    try:
        async for event in run_playground(
            body.prompt.strip(),
            files=body.files,
            think=body.think,
            fix_error=body.fix_error,
        ):
            yield emit_sse(None, event)
    except (openai.APIError, httpx.HTTPError) as exc:
        logger.warning("playground pipeline failed: %s", exc)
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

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

# What generated React code may import. The preview serves exactly these:
# LIBRARIES in frontend/app/playground/previewFrame.ts and the entries in
# frontend/scripts/build-playground-runtime.mjs must name the same packages.
PLAYGROUND_LIBRARIES = "react, lucide-react (icons), recharts (charts)"

# The page works out what it got from the fence tag, so the model picks the kind.
# Each rule matches what the preview can do (docs/specs/Playground.md §6–§7).
PLAYGROUND_PROMPT = (
    "You write one complete, self-contained file. Reply with a single fenced code "
    "block and nothing else: no explanation before or after it.\n"
    "- A React component or app: ```jsx, with `export default function App()`. "
    f"The only packages you can import are {PLAYGROUND_LIBRARIES}. Style with "
    "Tailwind CSS classes (no CSS files, no CSS imports). Keep state in React: "
    "localStorage and sessionStorage don't work here.\n"
    "- A page that needs no framework: ```html, a full HTML document with inline "
    "<style> and <script>. No external scripts, stylesheets or fonts.\n"
    "- A graphic: ```svg.\n"
    "- A document: ```markdown.\n"
    "The preview has no network: no fetch or API calls, no external images. Use "
    "inline SVG, emoji or CSS for visuals, and made-up sample data where data is needed.\n"
    "Make it work on the first try: no placeholders, no TODOs, no '...'."
)

FIX_PROMPT = "That failed with:\n{error}\n\nReturn the whole corrected file, in the same format."


class PlaygroundFix(BaseModel):
    code: str = Field(min_length=1, max_length=200_000)
    error: str = Field(min_length=1, max_length=5_000)


class PlaygroundRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)
    think: bool = False
    # The code that failed and its error: the model gets them back as the
    # previous turn and returns a corrected file.
    fix: PlaygroundFix | None = None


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
    if body.fix:
        messages += [
            {"role": "assistant", "content": f"```\n{body.fix.code}\n```"},
            {"role": "user", "content": FIX_PROMPT.format(error=body.fix.error)},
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

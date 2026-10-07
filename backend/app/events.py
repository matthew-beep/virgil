"""Stream event protocol between the backend and its clients.

Every response from POST /api/chat is NDJSON: one JSON object per line, each with a
"type" field. A stream is: one `conversation` event if the request started a new
conversation, then zero or more `thinking` / `token` events, then exactly one
`done` or `error`.

The stream can stay open briefly after `done` (title generation for a new
conversation). Clients treat `done` as the end of the reply and refetch the
conversation list when the stream closes.

Trimmed from the agents repo's events.py — the agent/tool events come back when
the orchestrator does.
"""

import json
from typing import Literal, Required, TypedDict
from uuid import UUID


class ConversationEvent(TypedDict):
    # First event when the request created a conversation: its id, so the client
    # can address follow-up messages to it.
    type: Literal["conversation"]
    id: str


class ThinkingEvent(TypedDict):
    # A chunk of the model's reasoning (thinking mode only). Not part of the answer.
    type: Literal["thinking"]
    content: str


class TokenEvent(TypedDict):
    # A chunk of the answer itself.
    type: Literal["token"]
    content: str


class DoneEvent(TypedDict, total=False):
    # Always last on success. Stats come from llama-server's `timings` block;
    # any field can be missing if the server didn't report it — except `type`.
    type: Required[Literal["done"]]
    finish_reason: str  # "stop" = natural end, "length" = ran out of context
    ctx_used: int  # tokens now occupying the context window (history + reply)
    ctx_max: int  # the server's context size (-c)
    ttft_ms: int  # request start -> first thinking/token chunk
    total_ms: int
    prompt_tokens: int  # prompt tokens actually processed (cache hits excluded)
    prompt_per_sec: float
    gen_tokens: int
    gen_per_sec: float


class ErrorEvent(TypedDict):
    # Terminal: the stream ends after this. `message` is safe to show the user.
    type: Literal["error"]
    message: str


Event = ConversationEvent | ThinkingEvent | TokenEvent | DoneEvent | ErrorEvent


def emit(event: Event) -> str:
    """Serialize one event as an NDJSON line."""
    return json.dumps(event) + "\n"


def conversation_event(conversation_id: UUID) -> ConversationEvent:
    return {"type": "conversation", "id": str(conversation_id)}


def thinking_event(content: str) -> ThinkingEvent:
    return {"type": "thinking", "content": content}


def token_event(content: str) -> TokenEvent:
    return {"type": "token", "content": content}


def error_event(message: str) -> ErrorEvent:
    return {"type": "error", "message": message}

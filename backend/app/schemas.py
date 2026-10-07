"""Request and response bodies for the HTTP API, as Pydantic models.

This file is the API contract: what the frontend sends and gets back. It is
kept apart from `models.py` (the database tables) on purpose — the two diverge
as columns get added that must never reach the browser, or responses gain
fields that aren't stored.

FastAPI publishes these in its OpenAPI spec (/openapi.json), which is where the
frontend's TypeScript types will be generated from. The NDJSON stream events
from POST /chat aren't part of that spec; they live in `events.py`.
"""

from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    # No "system" role from clients — the backend owns the system prompt.
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    think: bool = False

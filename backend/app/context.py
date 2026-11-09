"""What the model sees of a conversation, and keeping it inside the context window.

The prompt is the system prompt (plus the conversation's summary, once it has
one), then every message after the summary, word for word. It's kept at or under
summary_trigger × n_ctx so the reply always has room; past that, the oldest
messages are folded into the summary until the prompt is down to summary_target.
`messages` itself is never changed: the summary is a cache for building prompts.
See docs/specs/"Conversations and Chat.md" §4.
"""

import logging
import time
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.config import get_settings
from app.db import get_sessionmaker
from app.event_log import record_event
from app.models import Conversation, Message

logger = logging.getLogger("virgil.context")

# Lives server-side so behavior isn't set by whatever the client sends.
# The second sentence: asked how one of its own features worked, with only an
# unrelated health check as evidence, the reply invented a plausible mechanism.
SYSTEM_PROMPT = (
    "You are Virgil, a helpful assistant for a homelab. Be concise and direct. "
    "Don't describe how your own code or features work unless this turn's evidence "
    "shows it; if it doesn't, say you didn't look it up."
)

# Chat-template tokens around each message (<|im_start|>role\n … <|im_end|>\n),
# added when messages are counted one by one. Only steers which messages get
# folded: the prompt itself is always counted exactly.
MESSAGE_OVERHEAD = 5

# Room for SUMMARY_INSTRUCTIONS and the request around the notes, when sizing
# the messages one summary call can take.
SUMMARY_CALL_OVERHEAD = 500

SUMMARY_INSTRUCTIONS = (
    "You keep notes on a conversation between a user and Virgil, an assistant. "
    "Update the notes with the new messages below. Keep what's needed to continue "
    "the conversation: facts about the user's setup, decisions made, open questions, "
    "and the user's preferences. Write terse bullet notes, not a narrative. "
    "Drop anything the new messages supersede. Reply with the notes only."
)


class EmptySummary(Exception):
    """The summary call returned no text; saving it would lose what was folded."""


async def load_prompt(conversation_id: UUID) -> list[dict]:
    """The prompt as of now: system (+ summary), then every message after it."""
    async with get_sessionmaker()() as session:
        conversation = await session.get_one(Conversation, conversation_id)
        history = await _unsummarized(session, conversation)
    return build_prompt(conversation.summary, history)


def build_prompt(summary: str | None, history: Sequence[Message]) -> list[dict]:
    # One system message, the summary appended to it: some Qwen chat templates
    # only expect a system message at index 0.
    system = SYSTEM_PROMPT
    if summary:
        system += f"\n\nEarlier in this conversation (your notes):\n{summary}"
    return [{"role": "system", "content": system}, *({"role": m.role, "content": m.content} for m in history)]


def prompt_cap(n_ctx: int) -> int:
    """The most tokens a prompt may take; the reply gets the rest."""
    return int(get_settings().summary_trigger * n_ctx)


async def ensure_within_budget(conversation_id: UUID, think: bool) -> bool:
    """If the prompt is over the cap, fold the oldest messages into the summary
    until it's at or under summary_target × n_ctx. True if a summary was saved.

    Reads the conversation itself rather than trusting a caller's snapshot. No
    locking: a conversation has one job at a time, and both callers run inside
    it. Raises openai and httpx errors and EmptySummary; the caller decides what a
    failure means.
    """
    settings = get_settings()
    n_ctx = await llm.get_context_size()
    if n_ctx is None:
        return False
    async with get_sessionmaker()() as session:
        conversation = await session.get_one(Conversation, conversation_id)
        history = await _unsummarized(session, conversation)
    old_summary = conversation.summary

    total = await llm.count_prompt(build_prompt(old_summary, history), think)
    # The after-reply check fires on ctx_used, which counts the reply's thinking
    # too: the exact count decides.
    if total <= prompt_cap(n_ctx):
        return False

    # The prompt once the picked messages are folded, with room for the new
    # summary. The old summary stays counted, so this folds a little more than
    # needed, never less.
    projected = total + settings.summary_max_tokens
    target = settings.summary_target * n_ctx
    keep_from = _keep_from(history, settings.summary_keep_turns)
    picked: list[Message] = []
    # Never the last message: the current question, or the reply just saved.
    for i, message in enumerate(history[:-1]):
        # The kept exchanges are folded only while the prompt is still over the cap.
        if projected <= (target if i < keep_from else prompt_cap(n_ctx)):
            break
        projected -= await llm.count_text(message.content) + MESSAGE_OVERHEAD
        picked.append(message)
    if not picked:
        return False

    summary = old_summary
    for batch in await _batches(picked, n_ctx):
        summary = await _fold(conversation_id, summary, batch)

    async with get_sessionmaker()() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(summary=summary, summarized_up_to_id=picked[-1].id, last_summarized_at=func.now())
        )
        await session.commit()
    record_event(
        "summary.done",
        conversation_id=conversation_id,
        messages=len(picked),
        up_to_id=picked[-1].id,
        tokens_before=total,
        tokens_after_est=projected,
        n_ctx=n_ctx,
    )
    return True


async def drop_oldest(prompt: list[dict], think: bool, n_ctx: int) -> tuple[list[dict], int]:
    """The last resort when summarizing failed: leave the oldest messages out of
    the prompt (never the database) until it fits under the cap. Never the current
    message. Returns the prompt and how many were left out."""
    dropped = 0
    while len(prompt) > 2 and await llm.count_prompt(prompt, think) > prompt_cap(n_ctx):
        prompt = [prompt[0], *prompt[2:]]
        dropped += 1
    return prompt, dropped


def _keep_from(history: Sequence[Message], keep_turns: int) -> int:
    """Index where the last `keep_turns` exchanges start. An exchange starts at a
    user message, so an unanswered question followed by a new one counts as one."""
    starts = [i for i, m in enumerate(history) if m.role == "user" and (i == 0 or history[i - 1].role != "user")]
    return starts[-keep_turns] if len(starts) >= keep_turns else 0


async def _batches(picked: list[Message], n_ctx: int) -> list[list[Message]]:
    """Split the picked messages so each summary call fits under the cap. Usually
    one batch; more only after a very long stretch, e.g. a large paste that just fit."""
    room = prompt_cap(n_ctx) - 2 * get_settings().summary_max_tokens - SUMMARY_CALL_OVERHEAD
    batches: list[list[Message]] = []
    current: list[Message] = []
    size = 0
    for message in picked:
        tokens = await llm.count_text(message.content) + MESSAGE_OVERHEAD
        if current and size + tokens > room:
            batches.append(current)
            current, size = [], 0
        current.append(message)
        size += tokens
    return [*batches, current]


async def _fold(conversation_id: UUID, summary: str | None, batch: list[Message]) -> str:
    """One non-thinking call: the current notes plus these messages → new notes."""
    transcript = "\n\n".join(f"{m.role.upper()}: {m.content}" for m in batch)
    start = time.monotonic()
    call = {"conversation_id": conversation_id, "name": "summarize", "messages": len(batch)}
    try:
        notes = await llm.complete(
            [
                {"role": "system", "content": SUMMARY_INSTRUCTIONS},
                {"role": "user", "content": f"Current notes:\n{summary or '(none yet)'}\n\nNew messages:\n{transcript}"},
            ],
            max_tokens=get_settings().summary_max_tokens,
        )
    except Exception as exc:
        # The caller records summary.failed with the detail.
        record_event("llm.call", "warning", **call, status="error", total_ms=_ms_since(start), error_type=type(exc).__name__)
        raise
    record_event("llm.call", **call, status="ok" if notes.strip() else "empty", total_ms=_ms_since(start))
    if not notes.strip():
        raise EmptySummary
    return notes.strip()


def _ms_since(start: float) -> int:
    return round((time.monotonic() - start) * 1000)


async def _unsummarized(session: AsyncSession, conversation: Conversation) -> list[Message]:
    return list(
        await session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id, Message.id > (conversation.summarized_up_to_id or 0))
            .order_by(Message.id)
        )
    )

"""One chat turn: save the question, stream the reply, save the reply, title.

Kept apart from the HTTP endpoint on purpose. `start_turn` does the quick
database work up front (where a 404 can still be a real HTTP status);
`run_turn` yields event dicts, not NDJSON — the endpoint serializes them today,
and in Phase 1b the job task runs the same generator and publishes the events
to the job's log instead. See docs/specs/"Conversations and Chat.md" §4.

Not yet: stop. A reply cut short (disconnect, model error) is lost and only the
question remains — `messages.stopped` stays false until stop is built.
"""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

import openai
from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError

from app import llm
from app.api.conversations import get_owned_conversation
from app.db import get_sessionmaker
from app.events import Event, conversation_event, error_event
from app.models import Conversation, Message
from app.schemas import ChatRequest
from app.titles import generate_title, placeholder_title

logger = logging.getLogger("virgil.turns")

# Lives server-side so behavior isn't set by whatever the client sends.
SYSTEM_PROMPT = "You are Virgil, a helpful assistant for a homelab. Be concise and direct."


@dataclass
class Turn:
    conversation_id: UUID
    # This request created the conversation: the client needs the id.
    is_new: bool
    # No assistant message saved yet: the reply, if it succeeds, gets a title.
    is_first_reply: bool
    question: str
    # System prompt + full history, ready for the model.
    prompt: list[dict]
    think: bool


async def start_turn(body: ChatRequest, user_id: UUID) -> Turn:
    """Find or create the conversation, save the question, load the history.

    Commits before returning, so no connection is held while the reply streams.
    """
    async with get_sessionmaker()() as session:
        if body.conversation_id is not None:
            conversation = await get_owned_conversation(session, body.conversation_id, user_id)
        else:
            conversation = Conversation(user_id=user_id, title=placeholder_title(body.content))
            session.add(conversation)
            # INSERT now, so the database-generated id is available below.
            await session.flush()

        session.add(Message(conversation_id=conversation.id, role="user", content=body.content))
        conversation.updated_at = func.now()
        # The query flushes the pending insert first, so the new question is included.
        history = list(
            await session.scalars(
                select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
            )
        )
        await session.commit()

    return Turn(
        conversation_id=conversation.id,
        is_new=body.conversation_id is None,
        is_first_reply=not any(m.role == "assistant" for m in history),
        question=body.content,
        prompt=[
            {"role": "system", "content": SYSTEM_PROMPT},
            *({"role": m.role, "content": m.content} for m in history),
        ],
        think=body.think,
    )


async def run_turn(turn: Turn) -> AsyncIterator[Event]:
    """Stream the reply, save it, then title a conversation's first reply.

    The HTTP status is already 200 once this runs, so failures travel as a
    final `error` event — the client treats it as terminal, like `done`.
    """
    if turn.is_new:
        yield conversation_event(turn.conversation_id)

    answer: list[str] = []
    try:
        async for event in llm.stream_chat(turn.prompt, turn.think):
            if event["type"] == "token":
                answer.append(event["content"])
            if event["type"] != "done":
                yield event
                continue

            _log_done(event, turn.think)
            reply = "".join(answer)
            if not reply:
                # Possible with thinking on: the token budget ran out mid-thought.
                yield error_event(
                    "The model ran out of room before answering."
                    if event.get("finish_reason") == "length"
                    else "The model returned an empty reply."
                )
                return
            # Save before sending `done`: a client may close the connection as soon
            # as it sees `done`, which would cancel a save scheduled after it.
            try:
                await _save_reply(turn.conversation_id, reply)
            except SQLAlchemyError:
                logger.exception("saving the reply failed")
                yield error_event("The reply couldn't be saved.")
                return
            yield event
    except openai.APIError as exc:
        yield error_event(_describe_llm_error(exc))
        return

    # After `done`: the stream stays open until this finishes, so the client's
    # refetch on stream close sees the new title.
    if turn.is_first_reply:
        await generate_title(turn.conversation_id, turn.question, "".join(answer))


async def _save_reply(conversation_id: UUID, content: str) -> None:
    model = await llm.get_model_name()
    async with get_sessionmaker()() as session:
        session.add(Message(conversation_id=conversation_id, role="assistant", content=content, model=model))
        await session.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(updated_at=func.now())
        )
        await session.commit()


def _describe_llm_error(exc: openai.APIError) -> str:
    """A message safe to show the user; the detail goes to the log."""
    # Order matters: APITimeoutError is a subclass of APIConnectionError, and both
    # (plus APIStatusError) are subclasses of APIError.
    if isinstance(exc, openai.APITimeoutError):
        logger.warning("llm timed out")
        return "The model server timed out."
    if isinstance(exc, openai.APIConnectionError):
        logger.warning("llm unreachable: %s", exc)
        return "Can't reach the model server. Is llama-server running on central?"
    if isinstance(exc, openai.APIStatusError):
        # Non-2xx before streaming started — e.g. 400 when the conversation is
        # larger than the context window, or 401 once --api-key is set and ours is wrong.
        # exc.message is the SDK's "Error code: 400 - {...}" wrapper; llama-server's
        # own readable message is in the parsed body when there is one.
        detail = exc.body.get("message") if isinstance(exc.body, dict) else None
        logger.warning("llm HTTP %s: %s", exc.status_code, exc.message)
        return f"Model server error ({exc.status_code}): {detail or exc.message}"
    # An error the server reported mid-stream.
    logger.warning("llm stream error: %s", exc)
    return f"Model server error: {exc.message}"


def _log_done(event: dict, think: bool) -> None:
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

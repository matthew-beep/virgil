"""One chat turn: save the question, stream the reply, save the reply, title.

Kept apart from the HTTP endpoint on purpose. `start_turn` does the quick
database work up front (where a 404 or 409 can still be a real HTTP status) and
claims the conversation for a job; `run_turn` is that job's body, yielding
event dicts into the job's log. See docs/specs/"Conversations and Chat.md" §4.

A reply cut short (stop, a model error partway, the deadline, a clean
shutdown) keeps the answer text it had, saved with `messages.stopped = true`.
Closing the tab doesn't cut it short: the job runs on. A reply that runs out of
room in the context window is saved too, with `messages.truncated = true`.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

import httpx
import openai
from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError

from app import context, jobs, llm
from app.api.conversations import get_owned_conversation
from app.config import get_settings
from app.context import SYSTEM_PROMPT
from app.db import get_sessionmaker
from app.events import Event, error_event, status_event
from app.models import Conversation, Message
from app.schemas import ChatRequest
from app.titles import generate_title, placeholder_title

logger = logging.getLogger("virgil.turns")

# The jobs row's `type` for a chat reply.
JOB_TYPE = "chat_reply"


@dataclass
class Turn:
    # The claimed job this turn runs as; the endpoint starts it.
    job_id: UUID
    conversation_id: UUID
    # No assistant message saved yet: the reply, if it succeeds, gets a title.
    is_first_reply: bool
    question: str
    think: bool


class NothingToRegenerate(Exception):
    """Regenerate asked for, but the conversation's last message already has a reply."""


class MessageTooLong(Exception):
    """The message can't fit the context window even with the history summarized."""


async def start_turn(body: ChatRequest, user_id: UUID) -> Turn:
    """Find or create the conversation, claim it for a job, save the question.
    The job builds the prompt itself (app/context.py): summarizing may change it.

    The claim and the question commit together, before returning, so no
    connection is held while the reply streams. Raises jobs.ConversationBusy if
    a reply is already running; the session then rolls back and nothing is saved.

    Regenerate is the same turn without saving a question: it answers the last
    message, which must be the user's (the reply failed, came back empty, or was
    lost to a restart), else NothingToRegenerate. The check comes after the
    claim, so no other job can add a reply between the two.

    Before any of that, a new message too long to ever fit is refused with
    MessageTooLong, so nothing is saved for it.
    """
    # A regenerated question was checked when it was sent.
    if not body.regenerate:
        await _check_size(body.content, body.think)

    async with get_sessionmaker()() as session:
        if body.conversation_id is not None:
            conversation = await get_owned_conversation(session, body.conversation_id, user_id)
        else:
            conversation = Conversation(user_id=user_id, title=placeholder_title(body.content))
            session.add(conversation)
            # INSERT now, so the database-generated id is available below.
            await session.flush()

        job_id = await jobs.create_job(session, user_id=user_id, type=JOB_TYPE, conversation_id=conversation.id)
        if not body.regenerate:
            session.add(Message(conversation_id=conversation.id, role="user", content=body.content))
        conversation.updated_at = func.now()
        # The query flushes the pending insert first, so the new question is included.
        history = list(
            await session.scalars(
                select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
            )
        )
        if not history or history[-1].role != "user":
            # Only reachable when regenerating; rolls back the claim.
            raise NothingToRegenerate
        await session.commit()

    return Turn(
        job_id=job_id,
        conversation_id=conversation.id,
        is_first_reply=not any(m.role == "assistant" for m in history),
        question=history[-1].content,
        think=body.think,
    )


async def _check_size(content: str, think: bool) -> None:
    """Raise MessageTooLong if system + summary allowance + this message is over
    the prompt cap.

    Only what summarizing can't shrink is counted: the history, however long,
    can always be folded into a summary (docs/specs/"Conversations and Chat.md"
    §4.4). Skipped when llama-server can't be reached: the job then reports that,
    as before. Runs before the transaction, so no connection waits on llama-server.
    """
    n_ctx = await llm.get_context_size()
    if n_ctx is None:
        return
    try:
        tokens = await llm.count_prompt(
            [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}], think
        )
    except httpx.HTTPError:
        logger.warning("size check skipped: couldn't count the message", exc_info=True)
        return
    settings = get_settings()
    if tokens + settings.summary_max_tokens > settings.summary_trigger * n_ctx:
        logger.info("message refused: %s tokens, n_ctx %s", tokens, n_ctx)
        raise MessageTooLong


async def run_turn(turn: Turn) -> AsyncIterator[Event]:
    """The reply job's body: build the prompt (summarizing first if it's over
    the cap), stream the reply, save it, summarize if the conversation has now
    reached the cap, then title a conversation's first reply.

    Runs detached from any request, so failures travel as a final `error`
    event — terminal, like `done`. The title runs after it as follow-up work.
    """
    answer: list[str] = []
    # True once the reply has been dealt with: saved, reported empty, or kept
    # as cut short. Reaching `finally` without it means the reply was cut short.
    settled = False
    try:
        # Pre-request check (§4.4): the exact count decides.
        prompt = await context.load_prompt(turn.conversation_id)
        prompt_tokens = await _count_prompt(prompt, turn.think)
        dropped = 0
        if prompt_tokens and prompt_tokens.tokens > context.prompt_cap(prompt_tokens.n_ctx):
            yield status_event("Summarizing conversation…")
            await _summarize(turn, "before the request")
            prompt = await context.load_prompt(turn.conversation_id)
            prompt_tokens = await _count_prompt(prompt, turn.think)
            if prompt_tokens and prompt_tokens.tokens > context.prompt_cap(prompt_tokens.n_ctx):
                # Summarizing failed: leave the oldest messages out of this prompt.
                prompt, dropped = await context.drop_oldest(prompt, turn.think, prompt_tokens.n_ctx)
                prompt_tokens = await _count_prompt(prompt, turn.think)
                logger.warning("left the oldest %s messages out of the prompt", dropped)

        budget = _thinking_budget(prompt_tokens) if turn.think else None
        async for event in llm.stream_chat(prompt, turn.think, budget):
            if event["type"] == "token":
                answer.append(event["content"])
            if event["type"] != "done":
                yield event
                continue

            if dropped:
                event["dropped_messages"] = dropped
            _log_done(event, turn.think, prompt_tokens, budget)
            settled = True
            reply = "".join(answer)
            # "length" can only mean the context window filled: no max_tokens is
            # sent (docs/specs/"Conversations and Chat.md" §4.3).
            truncated = event.get("finish_reason") == "length"
            if not reply:
                # Possible with thinking on: the room ran out mid-thought.
                yield error_event(
                    "The model ran out of room before answering."
                    if truncated
                    else "The model returned an empty reply."
                )
                return
            # Save before sending `done`: a client that sees `done` refetches the
            # conversation and expects the reply in it.
            try:
                await _save_reply(turn.conversation_id, reply, truncated=truncated)
            except SQLAlchemyError:
                logger.exception("saving the reply failed")
                yield error_event("The reply couldn't be saved.")
                return
            # After-reply check (§4.6): free, from the stats. Before `done`, so
            # the next send can't start while this summary is still running.
            ctx_max = event.get("ctx_max")
            if ctx_max and event.get("ctx_used", 0) > context.prompt_cap(ctx_max):
                yield status_event("Summarizing conversation…")
                await _summarize(turn, "after the reply")
            yield event
    except openai.APIError as exc:
        # Possibly partway through the reply: keep what arrived before reporting it.
        settled = True
        await _keep_cut_short(turn.conversation_id, answer)
        yield error_event(_describe_llm_error(exc))
        return
    finally:
        # Stop, the deadline or shutdown: a CancelledError (or the job closing
        # this generator) is passing through.
        if not settled:
            await _keep_cut_short(turn.conversation_id, answer)

    # After `done`: the job's `end` waits for this, so the client's refetch on
    # `end` sees the new title.
    if turn.is_first_reply:
        await generate_title(turn.conversation_id, turn.question, "".join(answer))


async def _summarize(turn: Turn, when: str) -> None:
    """ensure_within_budget, with a failure only logged: before the request the
    caller falls back to leaving messages out; after the reply, the next turn's
    pre-request check tries again."""
    try:
        await context.ensure_within_budget(turn.conversation_id, turn.think)
    except (openai.APIError, httpx.HTTPError, context.EmptySummary):
        logger.exception("summarizing %s failed", when)


@dataclass
class _PromptCount:
    tokens: int
    n_ctx: int


async def _count_prompt(prompt: list[dict], think: bool) -> _PromptCount | None:
    """The prompt's exact size and the window it goes into. None if llama-server
    can't be counted against: the request then succeeds or fails on its own."""
    n_ctx = await llm.get_context_size()
    if n_ctx is None:
        return None
    try:
        return _PromptCount(await llm.count_prompt(prompt, think), n_ctx)
    except httpx.HTTPError:
        logger.warning("couldn't count the prompt", exc_info=True)
        return None


def _thinking_budget(count: _PromptCount | None) -> int | None:
    """Thinking tokens that still leave thinking_answer_allowance for the answer
    (docs/specs/"Conversations and Chat.md" §4.3). None (no cap) without a count.
    0 ends the thinking at once: the prompt is already within the allowance of n_ctx."""
    if count is None:
        return None
    return max(0, count.n_ctx - count.tokens - get_settings().thinking_answer_allowance)


async def _keep_cut_short(conversation_id: UUID, answer: list[str]) -> None:
    """Save the answer text so far with stopped = true. Nothing if there's none
    yet (cut short while thinking).

    Shielded: a second cancel (stop again, the deadline, shutdown) can't
    interrupt the write. If one arrives, this await raises at once but the save
    itself runs to the end.
    """
    if not answer:
        return
    try:
        await asyncio.shield(_save_reply(conversation_id, "".join(answer), stopped=True))
    except SQLAlchemyError:
        logger.exception("saving the cut-short reply failed")


async def _save_reply(
    conversation_id: UUID, content: str, *, stopped: bool = False, truncated: bool = False
) -> None:
    model = await llm.get_model_name()
    async with get_sessionmaker()() as session:
        session.add(
            Message(
                conversation_id=conversation_id,
                role="assistant",
                content=content,
                model=model,
                stopped=stopped,
                truncated=truncated,
            )
        )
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


def _log_done(event: dict, think: bool, count: _PromptCount | None, budget: int | None) -> None:
    # counted = our pre-request count; served = what llama-server processed
    # (cache_n + prompt_n). They should agree: a gap means the count renders the
    # prompt differently from the request (§4.4).
    served = event["ctx_used"] - event["gen_tokens"] if "ctx_used" in event else None
    logger.info(
        "chat done: finish=%s ttft=%sms total=%sms ctx=%s/%s prompt counted=%s served=%s "
        "gen=%s tok @ %s tok/s think=%s budget=%s",
        event.get("finish_reason"),
        event.get("ttft_ms"),
        event.get("total_ms"),
        event.get("ctx_used"),
        event.get("ctx_max"),
        count.tokens if count else None,
        served,
        event.get("gen_tokens"),
        event.get("gen_per_sec"),
        think,
        budget,
    )
    if count and served is not None and count.tokens != served:
        logger.warning("prompt count mismatch: counted %s, llama-server served %s", count.tokens, served)

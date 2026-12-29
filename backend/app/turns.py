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

from app import attachments, context, jobs, llm, request_context, vision
from app.api.conversations import get_owned_conversation
from app.config import get_settings
from app.context import SYSTEM_PROMPT
from app.db import get_sessionmaker
from app.event_log import record_event
from app.events import DoneEvent, Event, error_event, status_event, ui_action_event
from app.models import Conversation, Message
from app.agents.orchestrator import Evidence, RoutingFailed, fit_evidence, gather_evidence, with_evidence
from app.schemas import ChatRequest
from app.stage_targets import stage_target
from app.titles import generate_title, placeholder_title

logger = logging.getLogger("virgil.turns")

# The jobs row's `type` for a chat reply.
JOB_TYPE = "chat_reply"


@dataclass
class Turn:
    # The claimed job this turn runs as; the endpoint starts it.
    job_id: UUID
    user_id: UUID
    conversation_id: UUID
    # No assistant message saved yet: the reply, if it succeeds, gets a title.
    is_first_reply: bool
    # The question this turn answers. Regenerate gives two turns the same one.
    message_id: int
    question: str
    think: bool


class NothingToRegenerate(Exception):
    """Regenerate asked for, but the conversation's last message already has a reply."""


class MessageTooLong(Exception):
    """The message can't fit the context window even with the history summarized."""

    def __init__(self, tokens: int, limit: float) -> None:
        super().__init__(f"{tokens} tokens, limit {limit:.0f}")
        self.tokens = tokens
        self.limit = limit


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

    Images sent with it (attachment_ids) must be the caller's and not yet sent,
    else AttachmentsUnavailable; they're claimed in the same transaction as the
    question, so a failure saves neither.
    """
    content = body.content or ""
    # A regenerated question was checked when it was sent.
    if not body.regenerate:
        sizes = await attachments.unsent_sizes(user_id, body.attachment_ids)
        await _check_size(content, body.think, sum(vision.image_tokens(w, h) for w, h in sizes))

    async with get_sessionmaker()() as session:
        created = body.conversation_id is None
        if not created:
            conversation = await get_owned_conversation(session, body.conversation_id, user_id)
        else:
            conversation = Conversation(user_id=user_id, title=placeholder_title(content))
            session.add(conversation)
            # INSERT now, so the database-generated id is available below.
            await session.flush()

        job_id = await jobs.create_job(session, user_id=user_id, type=JOB_TYPE, conversation_id=conversation.id)
        if not body.regenerate:
            question = Message(conversation_id=conversation.id, role="user", content=content)
            session.add(question)
            if body.attachment_ids:
                # INSERT now, for the id the images are claimed by.
                await session.flush()
                await attachments.claim(session, user_id, body.attachment_ids, question.id)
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

    # After the commit, so these never describe a question that wasn't saved.
    ids = {"user_id": user_id, "conversation_id": conversation.id, "job_id": job_id}
    if created:
        record_event("conversation.created", **ids, title=conversation.title)
    if body.regenerate:
        record_event("message.regenerate", **ids)
    else:
        record_event("message.sent", **ids, length=len(content), images=len(body.attachment_ids), think=body.think)

    return Turn(
        job_id=job_id,
        user_id=user_id,
        conversation_id=conversation.id,
        is_first_reply=not any(m.role == "assistant" for m in history),
        message_id=history[-1].id,
        question=history[-1].content,
        think=body.think,
    )


async def _check_size(content: str, think: bool, image_tokens: int = 0) -> None:
    """Raise MessageTooLong if system + summary allowance + this message (its
    images included, `image_tokens`) is over the prompt cap.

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
        ) + image_tokens
    except httpx.HTTPError:
        logger.warning("size check skipped: couldn't count the message", exc_info=True)
        return
    settings = get_settings()
    # The message's share: the cap less what summarizing keeps for the summary.
    limit = settings.summary_trigger * n_ctx - settings.summary_max_tokens
    if tokens > limit:
        # Recorded as chat.rejected by the endpoint.
        raise MessageTooLong(tokens, limit)


async def run_turn(turn: Turn) -> AsyncIterator[Event]:
    """The reply job's body: build the prompt (summarizing first if it's over
    the cap), stream the reply, save it, summarize if the conversation has now
    reached the cap, then title a conversation's first reply.

    Runs detached from any request, so failures travel as a final `error`
    event — terminal, like `done`. The title runs after it as follow-up work.
    """
    answer: list[str] = []
    first_chunk = True
    # True once the reply has been dealt with: saved, reported empty, or kept
    # as cut short. Reaching `finally` without it means the reply was cut short.
    settled = False
    # For tools that read this conversation's own data (look_at_image). The job
    # runs in its own task, so this stays with this turn.
    request_context.conversation_id.set(turn.conversation_id)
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
                _record(turn, "context.dropped", "warning", messages=dropped)

        # The orchestrator loop: decisions, and any agents they choose. If the
        # first decision fails it raises RoutingFailed (below); after that, the
        # reply goes ahead with what was found.
        evidence = Evidence()
        # For the stage: the tool calls, and whether any decision said the user
        # asked to see what they touch (Core Model §5.2).
        tool_calls: list[dict] = []
        show = False
        async for event in gather_evidence(
            prompt,
            evidence,
            job_id=turn.job_id,
            user_id=turn.user_id,
            conversation_id=turn.conversation_id,
            message_id=turn.message_id,
        ):
            if event["type"] == "tool_call":
                tool_calls.append(event)
            elif event["type"] == "decision" and event["decision"].get("show"):
                show = True
            yield event
        # Before the reply, so a diagram asked for opens while it's written.
        if (target := stage_target(tool_calls)) is not None:
            action = "open" if show else "offer"
            _record(turn, "stage.ui_action", action=action, target=target)
            yield ui_action_event(action, target)
        decision_ms = evidence.decision_ms or None
        # Evidence at the end of the latest message, as in the decision calls,
        # so the reply reuses their prompt cache up to there.
        if evidence.text() and prompt_tokens:
            # Kept inside the window, and counted again so the thinking budget
            # and the served-vs-counted check include it.
            fitted = await fit_evidence(prompt, evidence, turn.think, prompt_tokens.n_ctx)
            prompt = fitted.prompt
            prompt_tokens = _PromptCount(fitted.tokens, prompt_tokens.n_ctx) if fitted.tokens is not None else None
            if fitted.excerpts_cut or fitted.messages_dropped:
                dropped += fitted.messages_dropped
                _record(
                    turn, "context.evidence_trimmed", "warning",
                    excerpts=fitted.excerpts_cut, messages=fitted.messages_dropped, tokens=fitted.tokens,
                )
        else:
            prompt = with_evidence(prompt, evidence)

        budget = _thinking_budget(prompt_tokens) if turn.think else None
        async for event in llm.stream_chat(prompt, turn.think, budget):
            if first_chunk and event["type"] in ("thinking", "token"):
                # Tells "the model answered, then stopped" from "it never answered".
                first_chunk = False
                _record(turn, "llm.first_token", name="chat_reply", chunk=event["type"])
            if event["type"] == "token":
                answer.append(event["content"])
            if event["type"] != "done":
                yield event
                continue

            if dropped:
                event["dropped_messages"] = dropped
            if decision_ms is not None:
                event["decision_ms"] = decision_ms
            _record_done(turn, event, prompt_tokens, budget)
            settled = True
            reply = "".join(answer)
            # "length" can only mean the context window filled: no max_tokens is
            # sent (docs/specs/"Conversations and Chat.md" §4.3).
            truncated = event.get("finish_reason") == "length"
            if not reply:
                # Possible with thinking on: the room ran out mid-thought.
                _record(turn, "reply.empty", "warning", finish_reason=event.get("finish_reason"))
                yield error_event(
                    "The model ran out of room before answering."
                    if truncated
                    else "The model returned an empty reply."
                )
                return
            # Save before sending `done`: a client that sees `done` refetches the
            # conversation and expects the reply in it.
            try:
                model = await _save_reply(turn.conversation_id, reply, truncated=truncated, stats=event)
            except (SQLAlchemyError, OSError, TimeoutError) as exc:
                logger.exception("saving the reply failed")
                _record(turn, "reply.save_failed", "error", error=str(exc))
                yield error_event("The reply couldn't be saved.")
                return
            _record(turn, "reply.saved", length=len(reply), truncated=truncated, model=model)
            # After-reply check (§4.6): free, from the stats. Before `done`, so
            # the next send can't start while this summary is still running.
            ctx_max = event.get("ctx_max")
            if ctx_max and event.get("ctx_used", 0) > context.prompt_cap(ctx_max):
                yield status_event("Summarizing conversation…")
                await _summarize(turn, "after the reply")
            yield event
    except RoutingFailed as exc:
        # Before any reply text, so nothing to keep. decide() already recorded
        # decision.failed.
        settled = True
        yield error_event(
            f"Virgil couldn't work out how to handle this message: {exc.reason}. "
            "Nothing was looked up or changed."
        )
        return
    except openai.APIError as exc:
        # Possibly partway through the reply: keep what arrived before reporting it.
        settled = True
        message = _describe_llm_error(exc)
        _record(
            turn, "llm.call", "error",
            name="chat_reply", status="error", think=turn.think,
            error_type=type(exc).__name__, error=str(exc), message=message,
        )
        await _keep_cut_short(turn, answer, why="model error")
        yield error_event(message)
        return
    finally:
        # Stop, the deadline or shutdown: a CancelledError (or the job closing
        # this generator) is passing through.
        if not settled:
            job = jobs.get_job(turn.job_id)
            await _keep_cut_short(turn, answer, why="stopped" if job and job.cancel_requested else "interrupted")

    # After `done`: the job's `end` waits for this, so the client's refetch on
    # `end` sees the new title.
    if turn.is_first_reply:
        await generate_title(turn.conversation_id, turn.question, "".join(answer), user_id=turn.user_id)


async def _summarize(turn: Turn, when: str) -> None:
    """ensure_within_budget, with a failure only logged: before the request the
    caller falls back to leaving messages out; after the reply, the next turn's
    pre-request check tries again. A database error counts as a failure too:
    after the reply it's already saved, and the turn must still end in `done`.
    Not TimeoutError: jobs._run tells the deadline's own from others by it."""
    try:
        await context.ensure_within_budget(turn.conversation_id, turn.think)
    except (openai.APIError, httpx.HTTPError, context.EmptySummary, SQLAlchemyError, OSError) as exc:
        logger.exception("summarizing %s failed", when)
        _record(turn, "summary.failed", "error", when=when, error_type=type(exc).__name__, error=str(exc))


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


async def _keep_cut_short(turn: Turn, answer: list[str], why: str) -> None:
    """Save the answer text so far with stopped = true. Nothing if there's none
    yet (cut short while thinking).

    Shielded: a second cancel (stop again, the deadline, shutdown) can't
    interrupt the write. If one arrives, this await raises at once but the save
    itself runs to the end.
    """
    if not answer:
        return
    reply = "".join(answer)
    try:
        await asyncio.shield(_save_reply(turn.conversation_id, reply, stopped=True))
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        logger.exception("saving the cut-short reply failed")
        # record_event never awaits, so a second cancel can't stop it either.
        _record(turn, "reply.save_failed", "error", error=str(exc), cut_short=True)
    else:
        _record(turn, "reply.cut_short", length=len(reply), why=why)


async def _save_reply(
    conversation_id: UUID,
    content: str,
    *,
    stopped: bool = False,
    truncated: bool = False,
    stats: DoneEvent | None = None,
) -> str | None:
    """Save the assistant message, with the turn's `done` event as its stats when
    it finished. Returns the model name it was saved with."""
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
                # Without `type`: a saved reply's stats, not an event.
                stats={k: v for k, v in stats.items() if k != "type"} if stats is not None else None,
            )
        )
        await session.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(updated_at=func.now())
        )
        await session.commit()
    return model


def _describe_llm_error(exc: openai.APIError) -> str:
    """A message safe to show the user. The detail goes in the caller's llm.call event."""
    # Order matters: APITimeoutError is a subclass of APIConnectionError, and both
    # (plus APIStatusError) are subclasses of APIError.
    if isinstance(exc, openai.APITimeoutError):
        return "The model server timed out."
    if isinstance(exc, openai.APIConnectionError):
        return "Can't reach the model server. Is llama-server running on central?"
    if isinstance(exc, openai.APIStatusError):
        # Non-2xx before streaming started — e.g. 400 when the conversation is
        # larger than the context window, or 401 once --api-key is set and ours is wrong.
        # exc.message is the SDK's "Error code: 400 - {...}" wrapper; llama-server's
        # own readable message is in the parsed body when there is one.
        detail = exc.body.get("message") if isinstance(exc.body, dict) else None
        return f"Model server error ({exc.status_code}): {detail or exc.message}"
    # An error the server reported mid-stream.
    return f"Model server error: {exc.message}"


def _record_done(turn: Turn, event: dict, count: _PromptCount | None, budget: int | None) -> None:
    """The reply's llm.call event: the `done` stats, kept after the job is gone."""
    # counted = our pre-request count; served = what llama-server processed
    # (cache_n + prompt_n). They should agree: a gap means the count renders the
    # prompt differently from the request (§4.4).
    served = event["ctx_used"] - event["gen_tokens"] if "ctx_used" in event else None
    _record(
        turn, "llm.call",
        name="chat_reply",
        status="ok",
        finish_reason=event.get("finish_reason"),
        ttft_ms=event.get("ttft_ms"),
        total_ms=event.get("total_ms"),
        ctx_used=event.get("ctx_used"),
        ctx_max=event.get("ctx_max"),
        prompt_tokens=event.get("prompt_tokens"),
        prompt_counted=count.tokens if count else None,
        prompt_served=served,
        gen_tokens=event.get("gen_tokens"),
        gen_per_sec=event.get("gen_per_sec"),
        think=turn.think,
        budget=budget,
    )
    if count and served is not None and count.tokens != served:
        logger.warning("prompt count mismatch: counted %s, llama-server served %s", count.tokens, served)


def _record(turn: Turn, kind: str, level: str = "info", **data) -> None:
    # job_id comes from the contextvar: run_turn runs inside the job's task.
    record_event(kind, level, user_id=turn.user_id, conversation_id=turn.conversation_id, **data)

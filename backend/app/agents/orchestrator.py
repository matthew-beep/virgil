"""The decision step: one model call that fills in a form before the reply.

The form tracks what a turn is after and what it still needs. For now nothing
acts on it: it's saved to decision_log and sent to the stream, and the reply is
unchanged. See docs/specs/Orchestrator.md §2-§5.

Nothing that goes wrong here can cost the reply, so `decide` handles its own
failures and returns None.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import openai
from pydantic import ValidationError

from app import llm
from app.agents import AGENTS
from app.db import get_sessionmaker
from app.event_log import record_event
from app.models import DecisionLog
from app.schemas import Decision

logger = logging.getLogger("virgil.decision")

# Longer than this (no free connection, a hung server) and the row is given up
# on, so the reply doesn't wait behind it. The pool alone would wait 30 s.
WRITE_TIMEOUT_S = 5

# A form that hits this comes back as cut-off JSON, which fails validation.
MAX_TOKENS = 400

# What the model may choose: a registered agent, ask_user, or null.
ACTIONS = (*AGENTS, "ask_user")


class _Form(Decision):
    """The form as the model fills it in. Its JSON schema becomes llama-server's
    grammar, so next_action can only be a real agent: adding one to the registry
    is all it takes to make it choosable."""

    next_action: Literal[ACTIONS] | None


# One line per registered agent: the orchestrator chooses from its description.
AGENT_LIST = "\n".join(f"- {agent.name}: {agent.description}" for agent in AGENTS.values())

# Goes at the end of the latest message, so the decision and reply prompts match
# up to there and the reply can reuse the prompt cache (§3.2). The agent list
# only changes on restart, so it doesn't break the cache between turns.
INSTRUCTIONS = f"""

---
Decide the next step for this turn. Don't answer the user here.

Agents you can send work to:
{AGENT_LIST}

Fill in:
- objective: what the user wants, in one line.
- known: facts the user stated or tools returned. Not your general
  knowledge, not who you are, and not a restatement of the request.
- unknown: facts you'd have to ask for or look up to answer well. If you
  already know it, it isn't unknown. Don't list things that wouldn't
  change the answer, or questions about your own abilities.
- next_action: an agent's name if you need something it can find out.
  "ask_user" only if you can't give a useful answer without something
  only the user can tell you. Otherwise null.
- confidence: 0 to 1, how sure you are that you can answer well with what
  you have now. Use under 0.7 if the request is ambiguous or you're
  missing something you need.

Rules:
- Current state (is it up, is it running, what's loaded) always needs an
  agent. Never answer that from memory or from earlier in the conversation.
- General knowledge questions need no agent."""


@dataclass
class Decided:
    decision: Decision
    latency_ms: int


async def decide(
    prompt: list[dict], *, job_id: UUID, user_id: UUID, conversation_id: UUID, message_id: int
) -> Decided | None:
    """Fill in the form for this prompt and save it. `prompt` isn't changed: the
    reply uses it. None if the call failed or the form didn't parse.

    Stop, the deadline and shutdown still pass through: cancellation isn't an
    Exception, and it cuts the turn short here like anywhere else.
    """
    ids = {"user_id": user_id, "conversation_id": conversation_id}
    last = prompt[-1]
    messages = [*prompt[:-1], {**last, "content": last["content"] + INSTRUCTIONS}]

    start = time.perf_counter()
    try:
        raw, timings = await llm.complete_json(messages, _Form.model_json_schema(), MAX_TOKENS)
    except openai.APIError as exc:
        logger.warning("decision call failed: %s", exc)
        error = {"error_type": type(exc).__name__, "error": str(exc)}
        record_event("llm.call", "error", **ids, name="decision", status="error", total_ms=_ms_since(start), **error)
        record_event("decision.failed", "warning", **ids, **error)
        return None
    latency_ms = _ms_since(start)
    timings = timings or {}
    logger.info("decision form=%s", raw)
    record_event(
        "llm.call",
        **ids,
        name="decision",
        status="ok",
        total_ms=latency_ms,
        prompt_n=timings.get("prompt_n"),
        cache_n=timings.get("cache_n"),
        gen_tokens=timings.get("predicted_n"),
    )

    try:
        decision = _Form.model_validate_json(raw)
    except ValidationError as exc:
        logger.warning("decision form didn't parse: %s", exc)
        record_event(
            "decision.failed", "warning", **ids, error_type="ValidationError", error=str(exc), raw=raw[:500]
        )
        return None

    record_event(
        "decision.made", **ids, next_action=decision.next_action, confidence=decision.confidence, latency_ms=latency_ms
    )
    row = DecisionLog(
        job_id=job_id,
        round=1,
        user_id=user_id,
        conversation_id=conversation_id,
        message_id=message_id,
        decision=decision.model_dump(),
        latency_ms=latency_ms,
    )
    await _save(row, ids)
    return Decided(decision, latency_ms)


async def _save(row: DecisionLog, ids: dict) -> None:
    """Write the row in its own short session. A failure is logged and ignored.

    Every Exception, not just SQLAlchemyError: an unreachable database raises a
    plain OSError or TimeoutError, and neither may reach the reply.
    """
    try:
        async with asyncio.timeout(WRITE_TIMEOUT_S):
            async with get_sessionmaker()() as session:
                session.add(row)
                await session.commit()
    except Exception as exc:
        logger.exception("saving the decision failed")
        record_event("decision.save_failed", "error", **ids, error_type=type(exc).__name__, error=str(exc))


def _ms_since(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)

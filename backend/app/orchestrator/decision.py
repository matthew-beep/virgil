"""The decision step: one model call that fills in a form before the reply.

The form tracks what a turn is after and what it still needs. For now nothing
acts on it and nothing saves it: it goes to the log and the stream, and the
reply is unchanged. See docs/specs/Orchestrator.md §2-§3.
"""

import logging
import time

from app import llm
from app.schemas import Decision

logger = logging.getLogger("virgil.decision")

# A form that hits this comes back as cut-off JSON, which fails validation.
MAX_TOKENS = 400

# Goes at the end of the latest message, so the decision and reply prompts match
# up to there and the reply can reuse the prompt cache (§3.2).
INSTRUCTIONS = """

---
Decide the next step for this turn. Don't answer the user here.

Fill in:
- objective: what the user wants, in one line.
- known: facts the user stated or tools returned. Not your general
  knowledge, not who you are, and not a restatement of the request.
- unknown: facts you'd have to ask for or look up to answer well. If you
  already know it, it isn't unknown. Don't list things that wouldn't
  change the answer, or questions about your own abilities.
- next_action: "ask_user" only if you can't give a useful answer without
  something only the user can tell you. Otherwise null.
- confidence: 0 to 1, how sure you are that you can answer well with what
  you have now. Use under 0.7 if the request is ambiguous or you're
  missing something you need."""


async def decide(prompt: list[dict]) -> Decision:
    """Fill in the form for this prompt. `prompt` isn't changed: the reply uses it.

    Raises `openai` exceptions if the call fails, ValidationError if the form
    doesn't parse. Either way the raw output, if any, has been logged first.
    """
    last = prompt[-1]
    messages = [*prompt[:-1], {**last, "content": last["content"] + INSTRUCTIONS}]

    start = time.perf_counter()
    raw, timings = await llm.complete_json(messages, Decision.model_json_schema(), MAX_TOKENS)
    timings = timings or {}
    logger.info(
        "decision latency_ms=%d prompt_n=%s cache_n=%s form=%s",
        (time.perf_counter() - start) * 1000,
        timings.get("prompt_n"),
        timings.get("cache_n"),
        raw,
    )
    return Decision.model_validate_json(raw)

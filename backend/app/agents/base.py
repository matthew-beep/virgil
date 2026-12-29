"""What every agent is, and the one way to run one.

The orchestrator chooses an agent; the agent chooses tools from its own list.
Fixed agents are plain code that decides which tools to call, with no model
call. Model-loop agents ask the model, one step at a time, and see each
result before choosing the next. Both run tools the same way (_run_call).
See docs/specs/"Agent Loop.md" §3 and docs/specs/agents/"GitHub Agent.md" §6.
"""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

import openai

from app import llm
from app.config import local_zone
from app.agents.citations import attach_citations, citation_for
from app.agents.excerpts import attach_excerpts
from app.agents.steps import Steps
from app.event_log import record_event
from app.events import Event, agent_decision_event, tool_call_event
from app.tools import Tool, ToolResult, run_tool

# A tool result longer than this, as JSON, is cut before it's saved or shown to
# the model. A safety net: each tool keeps its own results smaller (the GitHub
# tools aim for 6,000-8,000 characters). The real limit is open (Agent Loop §9).
MAX_RESULT_CHARS = 9000

# Per model call in an agent's loop: a tool call is ~100 tokens, findings with a
# few quoted lines a few hundred. The default: an agent can set its own
# (Agent.max_tokens).
AGENT_MAX_TOKENS = 1024

# Low: picking tools and quoting code reward precision. At the server's default
# (1.0) the GitHub agent dropped lines from code it quoted (step 3).
AGENT_TEMPERATURE = 0.2

# Tool calls run per step; more are answered "ask again". Seven at once
# overflowed the context in step 3's first run.
MAX_CALLS_PER_STEP = 3

# Characters of tool results an agent's conversation holds, all steps together.
# At ~3.5 characters a token that's ~10k tokens, leaving room in a 16k window
# for the instructions, the tool schemas (~2.5k) and its answer.
RESULTS_CHARS_BUDGET = 36000

NO_ROOM = "Not shown: there's no room left for more results. Write your findings with what you have."

# Asked after the last step if the agent is still calling tools.
WRAP_UP = (
    "You've used all your steps. Don't call any more tools. Write your findings "
    "from what you have, and say what you didn't get to."
)


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Findings:
    """What an agent hands back to the orchestrator."""

    agent: str
    results: list[tuple[ToolCall, ToolResult]]
    # A model-loop agent's own summary. None for a fixed agent: its results speak.
    text: str | None = None
    # False when it stopped at its step cap or a model call failed, so the reply
    # can say so.
    complete: bool = True
    # What the agent says it achieved, from the word its findings start with.
    # A fixed agent's results are the answer. None: it didn't say.
    outcome: Literal["answered", "partial", "not_found"] | None = None
    # The code its findings cite, copied from its get_file results (excerpts.py).
    excerpts: list[dict[str, Any]] = field(default_factory=list)
    # The pages its findings cite as [n], from what its tools read (citations.py).
    citations: list[dict[str, Any]] = field(default_factory=list)

    @property
    def answered(self) -> bool:
        """Finished normally and didn't report a gap: nothing left for the
        orchestrator to decide (GitHub Agent §5.2). No outcome word counts as
        answered: PARTIAL and NOT FOUND are the signals, and a forgotten word
        once sent the same agent to reread the same file (~17 s)."""
        return self.complete and self.outcome in ("answered", None)


@dataclass(frozen=True)
class Agent:
    name: str
    # The orchestrator chooses from this line, so it has to say what the agent answers.
    description: str
    tools: list[Tool]
    # Fixed: plain code that picks the calls. Set this or `instructions`, not both.
    choose: Callable[[str], list[ToolCall]] | None = None
    # Model loop: the system prompt. "{date}" and "{time}" are replaced with
    # today's date and the time now, in the user's zone (fill_instructions), so
    # "this week" or "the last hour" can become a time.
    instructions: str | None = None
    # Model loop: model calls before it must write its findings.
    max_steps: int = 3
    # Model loop: the longest answer per model call, findings included. An
    # agent that writes up long sources (transcripts, threads) needs more.
    max_tokens: int = AGENT_MAX_TOKENS

    def __post_init__(self) -> None:
        if (self.choose is None) == (self.instructions is None):
            raise ValueError(f"{self.name}: set exactly one of choose or instructions")


def fill_instructions(instructions: str, now: datetime | None = None) -> str:
    """An agent's instructions with {date} and {time} filled in, in the user's
    zone (TIMEZONE): "Saturday, 2026-12-27" and "14:05 (UTC-08:00)". The
    offset is there so the agent can write a time the tools read the same way."""
    now = (now or datetime.now(local_zone())).astimezone(local_zone())
    offset = now.isoformat()[-6:]
    return instructions.replace("{date}", now.strftime("%A, %Y-%m-%d")).replace(
        "{time}", f"{now.strftime('%H:%M')} (UTC{offset})"
    )


async def run_agent(agent: Agent, query: str, steps: Steps) -> AsyncIterator[Event | Findings]:
    """Run an agent on a query.

    Yields a `tool_call` event as each tool finishes, after saving it as a step,
    so the trace shows it live; then the agent's Findings, always last.

    The loop runs the tools, not the model, so every call goes through one place.
    A call to a tool outside the agent's list is refused, so its list is what
    it's allowed to do.
    """
    allowed = {tool.name: tool for tool in agent.tools}
    results: list[tuple[ToolCall, ToolResult]] = []

    if agent.choose is not None:
        for call in agent.choose(query):
            result, event = await _run_call(agent, allowed, call, steps)
            yield event
            results.append((call, result))
        yield Findings(agent=agent.name, results=results, outcome="answered")
        return

    async for item in _model_loop(agent, allowed, query, steps, results):
        yield item


async def _model_loop(
    agent: Agent,
    allowed: dict[str, Tool],
    query: str,
    steps: Steps,
    results: list[tuple[ToolCall, ToolResult]],
) -> AsyncIterator[Event | Findings]:
    """Ask the model → save its decision → run what it asked for → give it the
    results → repeat, until it answers in text or runs out of steps.

    Its decisions are saved as `kind: "decision"` rows with `agent` set, holding
    `calls` or `findings` instead of the orchestrator's form.
    """
    assert agent.instructions is not None
    messages: list[dict] = [
        {"role": "system", "content": fill_instructions(agent.instructions)},
        {"role": "user", "content": query},
    ]
    schemas = [tool.openai_schema() for tool in agent.tools]
    room = RESULTS_CHARS_BUDGET

    for _ in range(agent.max_steps):
        if room <= 0:
            break
        turn = await _ask(agent, messages, schemas, steps)
        if turn is None:
            yield _unfinished(agent, results, "a model call failed")
            return

        if not turn.calls:
            if not turn.text.strip():
                # Empty: a failed step, not findings (Agent Loop §3.5).
                yield await _decision(agent, {"error": "empty answer"}, turn.ms, steps)
                yield _unfinished(agent, results, "its answer came back empty")
                return
            if turn.truncated:
                # Cut off by the token limit: keep what it wrote, marked, rather
                # than lose the work the steps before it did.
                text = turn.text.rstrip() + "\n\n[Findings cut off at the length limit.]"
                async for item in _finish(agent, results, text, turn.ms, steps, complete=False):
                    yield item
                return
            outcome, text = split_outcome(turn.text)
            async for item in _finish(agent, results, text, turn.ms, steps, outcome=outcome):
                yield item
            return

        yield await _decision(
            agent,
            {
                "calls": [{"name": c.name, "arguments": c.arguments} for c in turn.calls],
                # Text the model wrote alongside its calls, if any.
                "text": turn.text or None,
            },
            turn.ms,
            steps,
        )
        # Its own turn goes back in first, so it sees what it asked for, then
        # each result tagged with the call it answers, in the order it asked.
        messages.append(turn.message)
        outcomes: list[tuple[ToolCall, ToolResult]] = []
        async for event in _run_step(agent, allowed, turn.calls, steps, outcomes):
            yield event
        for n, (model_call, (call, result)) in enumerate(zip(turn.calls, outcomes)):
            if n >= MAX_CALLS_PER_STEP:
                # Refused, so not evidence, and it takes no room.
                messages.append({"role": "tool", "tool_call_id": model_call.id, "content": json.dumps({"error": result.error})})
                continue
            results.append((call, result))
            content = json.dumps(result.content if result.ok else {"error": result.error}, default=str)
            if len(content) > room:
                # The tool row keeps the full result; the model is told it's out of room.
                content = json.dumps({"error": NO_ROOM})
            room -= len(content)
            messages.append({"role": "tool", "tool_call_id": model_call.id, "content": content})

    # Out of steps while still calling tools: one last call with no tools.
    messages.append({"role": "user", "content": WRAP_UP})
    turn = await _ask(agent, messages, [], steps)
    if turn is None:
        yield _unfinished(agent, results, "its wrap-up call failed")
        return
    _, text = split_outcome(turn.text.strip())
    if not text:
        # Findings with no text would read as a fixed agent's and put every raw
        # result in the reply's prompt (Bugs and Issues B2).
        yield await _decision(agent, {"error": "empty answer"}, turn.ms, steps)
        yield _unfinished(agent, results, "its wrap-up came back empty")
        return
    async for item in _finish(agent, results, text, turn.ms, steps, complete=False):
        yield item


async def _finish(
    agent: Agent,
    results: list[tuple[ToolCall, ToolResult]],
    text: str | None,
    ms: int,
    steps: Steps,
    *,
    outcome: str | None = None,
    complete: bool = True,
) -> AsyncIterator[Event | Findings]:
    """Save and stream the findings with the excerpts they cite, then hand
    them back."""
    excerpts, unchecked = attach_excerpts(text or "", results)
    citations, uncited = attach_citations(text or "", results)
    step: dict[str, Any] = {"findings": text, "outcome": outcome, "excerpts": excerpts, "citations": citations}
    if unchecked:
        # Cited, but never fetched with get_file: no excerpt, so nothing shown.
        step["unchecked"] = unchecked
    if uncited:
        # [n] that matches no page this agent read: nothing shown for it.
        step["unchecked_citations"] = uncited
    if not complete:
        step["incomplete"] = True
    yield await _decision(agent, step, ms, steps)
    yield Findings(
        agent=agent.name, results=results, text=text, complete=complete, outcome=outcome,
        excerpts=excerpts, citations=citations,
    )


async def _decision(agent: Agent, fields: dict[str, Any], ms: int, steps: Steps) -> Event:
    """Save one of the agent's own decisions as a step; its stream event."""
    step = {"kind": "decision", "agent": agent.name, **fields}
    await steps.save(step, ms)
    return agent_decision_event(step, ms)


@dataclass(frozen=True)
class _Turn:
    text: str
    calls: list[llm.ModelCall]
    message: dict
    truncated: bool
    ms: int


async def _ask(agent: Agent, messages: list[dict], schemas: list[dict], steps: Steps) -> _Turn | None:
    """One model call in the loop, recorded as an llm.call event. None if it failed."""
    ids = {"user_id": steps.user_id, "conversation_id": steps.conversation_id}
    start = time.perf_counter()
    try:
        turn = await llm.complete_with_tools(messages, schemas, agent.max_tokens, AGENT_TEMPERATURE)
    except openai.APIError as exc:
        record_event(
            "llm.call", "error", **ids, name=agent.name, status="error",
            total_ms=_ms_since(start), error_type=type(exc).__name__, error=str(exc),
        )
        return None
    ms = _ms_since(start)
    timings = turn.timings or {}
    record_event(
        "llm.call", **ids, name=agent.name, status="ok", total_ms=ms,
        prompt_n=timings.get("prompt_n"), cache_n=timings.get("cache_n"), gen_tokens=timings.get("predicted_n"),
        tool_calls=[c.name for c in turn.calls],
    )
    return _Turn(turn.text, turn.calls, turn.message, turn.truncated, ms)


# The word, with any markdown or punctuation around it ("**PARTIAL:**").
_OUTCOME = re.compile(r"^\W*(ANSWERED|PARTIAL|NOT[ _]FOUND)\b[\s*_:\-–—]+", re.IGNORECASE)


def split_outcome(text: str) -> tuple[str | None, str]:
    """The outcome word a model-loop agent starts its findings with, and the
    findings without it. (None, text) if it didn't start with one."""
    match = _OUTCOME.match(text)
    if not match:
        return None, text
    word = match.group(1).upper().replace(" ", "_")
    return {"ANSWERED": "answered", "PARTIAL": "partial", "NOT_FOUND": "not_found"}[word], text[match.end():]


async def _run_step(
    agent: Agent,
    allowed: dict[str, Tool],
    model_calls: list[llm.ModelCall],
    steps: Steps,
    outcomes: list[tuple[ToolCall, ToolResult]],
) -> AsyncIterator[Event]:
    """Run one step's tool calls, yielding each tool_call event as it finishes,
    and fill `outcomes` with (call, result) in the order the model asked.

    Calls past MAX_CALLS_PER_STEP and calls with arguments that aren't a JSON
    object are answered first, without running anything. The rest run at the
    same time, so a step takes as long as its slowest call, not the sum
    (Agent Loop §3.2). If any of them is to a tool that changes something, the
    whole step runs one call at a time instead: an update mustn't race the
    create it depends on.
    """
    slots: list[tuple[ToolCall, ToolResult] | None] = [None] * len(model_calls)
    to_run: dict[int, ToolCall] = {}
    for n, model_call in enumerate(model_calls):
        if n >= MAX_CALLS_PER_STEP:
            # Every call needs an answer, so this one gets a refusal.
            refused = ToolResult(
                ok=False, error=f"Not run: at most {MAX_CALLS_PER_STEP} tool calls per step. Ask again if you still need it."
            )
            call = ToolCall(model_call.name)
            result, event = await _record_call(agent, call, refused, 0, steps)
            slots[n] = (call, result)
            yield event
            continue
        try:
            args = json.loads(model_call.arguments)
            if not isinstance(args, dict):
                raise ValueError("not an object")
        except ValueError:
            bad = ToolResult(ok=False, error=f"The arguments weren't a JSON object: {model_call.arguments[:200]}")
            call = ToolCall(model_call.name)
            result, event = await _record_call(agent, call, bad, 0, steps)
            slots[n] = (call, result)
            yield event
        else:
            to_run[n] = ToolCall(model_call.name, args)

    writes = any(allowed[c.name].mutating for c in to_run.values() if c.name in allowed)
    if writes or len(to_run) < 2:
        for n, call in to_run.items():
            result, event = await _run_call(agent, allowed, call, steps)
            slots[n] = (call, result)
            yield event
    else:
        # Plain tasks rather than a TaskGroup: a TaskGroup cancels its parent
        # task when a child fails, and this generator's task may be paused at
        # a yield, in its caller's code. run_tool never raises, so one failing
        # tool can't stop the others.
        tasks = {asyncio.create_task(_run_call(agent, allowed, call, steps)): n for n, call in to_run.items()}
        try:
            async for task in asyncio.as_completed(tasks):
                result, event = task.result()
                n = tasks[task]
                slots[n] = (to_run[n], result)
                yield event
        finally:
            # Stopped, cancelled or closed part way: leave nothing running.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    outcomes.extend(slot for slot in slots if slot is not None)


def _unfinished(agent: Agent, results: list[tuple[ToolCall, ToolResult]], why: str) -> Findings:
    # What the tools returned is still evidence; there's just no summary of it.
    return Findings(agent=agent.name, results=results, text=f"{agent.name} stopped early: {why}.", complete=False)


async def _run_call(agent: Agent, allowed: dict[str, Tool], call: ToolCall, steps: Steps) -> tuple[ToolResult, Event]:
    """Run one tool call, if it's in the agent's list, then record it."""
    tool = allowed.get(call.name)
    start = time.perf_counter()
    result = (
        await run_tool(tool, call.args)
        if tool
        else ToolResult(ok=False, error=f"{call.name} isn't one of {agent.name}'s tools")
    )
    if tool is not None:
        result = citation_for(tool, result, steps)
    return await _record_call(agent, call, result, _ms_since(start), steps)


async def _record_call(
    agent: Agent, call: ToolCall, result: ToolResult, latency_ms: int, steps: Steps
) -> tuple[ToolResult, Event]:
    """Trim the result, save it as a step, record a tool.call event, and return
    the result as kept and its stream event."""
    result = ToolResult(ok=result.ok, content=trim(result.content), error=result.error, citation=result.citation)
    step = {
        "kind": "tool",
        "agent": agent.name,
        "name": call.name,
        "args": call.args,
        "ok": result.ok,
        "result": result.content,
        "error": result.error,
    }
    await steps.save(step, latency_ms)
    record_event(
        "tool.call",
        "info" if result.ok else "warning",
        user_id=steps.user_id,
        conversation_id=steps.conversation_id,
        agent=agent.name,
        name=call.name,
        ok=result.ok,
        error=result.error,
        latency_ms=latency_ms,
    )
    return result, tool_call_event(step, latency_ms)


def _ms_since(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def trim(content: dict[str, Any] | None) -> dict[str, Any] | None:
    """The result as is, or cut to MAX_RESULT_CHARS of its JSON if it's longer.
    A cut result keeps its `ref`: the stage's target comes from it
    (app/stage_targets.py), and a big diagram is still that diagram."""
    if content is None:
        return None
    text = json.dumps(content, default=str)
    if len(text) <= MAX_RESULT_CHARS:
        return content
    kept = {"ref": content["ref"]} if isinstance(content.get("ref"), str) else {}
    return {"truncated": True, **kept, "chars": len(text), "start": text[:MAX_RESULT_CHARS]}

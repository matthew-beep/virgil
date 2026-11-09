"""What every agent is, and the one way to run one.

The orchestrator chooses an agent; the agent chooses tools from its own list.
Fixed agents are plain code that decides which tools to call, with no model
call. Model-loop agents ask the model, and arrive with slice 2.
See docs/specs/"Agent Loop.md" §3.
"""

import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from app.agents.steps import Steps
from app.event_log import record_event
from app.events import Event, tool_call_event
from app.tools import Tool, ToolResult, run_tool

# A tool result longer than this, as JSON, is cut before it's saved or shown to
# the model. A safety net for now: get_service_health's is ~150 characters.
# The real limit is open (Agent Loop §9).
MAX_RESULT_CHARS = 4000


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
    # False when it stopped at its step cap, so the reply can say so.
    complete: bool = True


@dataclass(frozen=True)
class Agent:
    name: str
    # The orchestrator chooses from this line, so it has to say what the agent answers.
    description: str
    tools: list[Tool]
    # Fixed: plain code that picks the calls. Set this or `instructions`, not both.
    choose: Callable[[str], list[ToolCall]] | None = None
    # Model loop (slice 2), which will also want its own temperature and max_tokens.
    instructions: str | None = None
    max_steps: int = 3

    def __post_init__(self) -> None:
        if (self.choose is None) == (self.instructions is None):
            raise ValueError(f"{self.name}: set exactly one of choose or instructions")


async def run_agent(agent: Agent, query: str, steps: Steps) -> AsyncIterator[Event | Findings]:
    """Run an agent on a query. Fixed agents only for now.

    Yields a `tool_call` event as each tool finishes, after saving it as a step,
    so the trace shows it live; then the agent's Findings, always last.

    The loop runs the tools, not the agent, so every step goes through one place.
    A call to a tool outside the agent's list is refused, so its list is what
    it's allowed to do.
    """
    if agent.choose is None:
        raise NotImplementedError("model-loop agents arrive with slice 2")
    allowed = {tool.name: tool for tool in agent.tools}
    results = []
    for call in agent.choose(query):
        tool = allowed.get(call.name)
        start = time.perf_counter()
        result = (
            await run_tool(tool, call.args)
            if tool
            else ToolResult(ok=False, error=f"{call.name} isn't one of {agent.name}'s tools")
        )
        latency_ms = int((time.perf_counter() - start) * 1000)
        result = ToolResult(ok=result.ok, content=trim(result.content), error=result.error)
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
        yield tool_call_event(step, latency_ms)
        results.append((call, result))
    yield Findings(agent=agent.name, results=results)


def trim(content: dict[str, Any] | None) -> dict[str, Any] | None:
    """The result as is, or cut to MAX_RESULT_CHARS of its JSON if it's longer."""
    if content is None:
        return None
    text = json.dumps(content, default=str)
    if len(text) <= MAX_RESULT_CHARS:
        return content
    return {"truncated": True, "chars": len(text), "start": text[:MAX_RESULT_CHARS]}

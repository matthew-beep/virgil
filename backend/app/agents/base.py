"""What every agent is, and the one way to run one.

The orchestrator chooses an agent; the agent chooses tools from its own list.
Fixed agents are plain code that decides which tools to call, with no model
call. Model-loop agents ask the model, and arrive with slice 2.
See docs/specs/"Agent Loop.md" §3.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.tools import Tool, ToolResult, run_tool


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


async def run_agent(agent: Agent, query: str) -> Findings:
    """Run an agent on a query. Fixed agents only for now.

    The loop runs the tools, not the agent, so every step goes through one place:
    step 4 adds saving each one and yielding its event here. A call to a tool
    outside the agent's list is refused, so its list is what it's allowed to do.
    """
    if agent.choose is None:
        raise NotImplementedError("model-loop agents arrive with slice 2")
    allowed = {tool.name: tool for tool in agent.tools}
    results = []
    for call in agent.choose(query):
        tool = allowed.get(call.name)
        result = (
            await run_tool(tool, call.args)
            if tool
            else ToolResult(ok=False, error=f"{call.name} isn't one of {agent.name}'s tools")
        )
        results.append((call, result))
    return Findings(agent=agent.name, results=results)

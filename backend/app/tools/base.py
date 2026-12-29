"""What every tool is, and the one way to run one.

A tool does one piece of work for an agent. Agents list the tools they may use
(app/agents/); the orchestrator never sees tools. See docs/specs/"Agent Loop.md" §3.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from app import request_context

logger = logging.getLogger("virgil.tools")


@dataclass(frozen=True)
class ToolResult:
    # The tool ran. Not whether what it checked is healthy: Qdrant being down is
    # ok=True with that in `content`. False only when the tool itself failed.
    ok: bool
    # A tool that reports health puts those statuses under "checks", name → "ok"
    # or a short reason, apart from plain facts; the trace dots only those.
    content: dict[str, Any] | None = None
    error: str | None = None
    # Set by the agent loop when the tool read a citable page: {n, url, title,
    # date}. n is the page's number for the turn, which the agent cites as [n].
    citation: dict[str, Any] | None = None


@dataclass(frozen=True)
class Tool:
    # What the model sees and what gets saved, so it stays put when the function
    # is renamed.
    name: str
    # The model chooses from this line, so it has to say what the tool answers.
    description: str
    # JSON schema for the arguments.
    args_schema: dict[str, Any]
    run: Callable[..., Awaitable[dict[str, Any]]]
    # Changes something. Only agents that are allowed to act get these.
    mutating: bool
    # Where its evidence comes from: a live observation, written-down knowledge,
    # or text from the open web.
    provenance: Literal["observed", "documented", "web"]
    # A tool that reads something an agent can cite: its result → {url, title,
    # date}, or None when there's nothing to cite. The loop numbers it for the
    # turn (app/agents/citations.py), so no agent-specific code knows which
    # tools these are.
    citation: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None

    def openai_schema(self) -> dict[str, Any]:
        """The tool as a model-loop agent offers it to llama-server (OpenAI tools)."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.args_schema},
        }


def caller_id() -> UUID:
    """The user a tool runs for. Set by auth in a chat turn, or by McpAuth from
    an API token; never taken from a tool's arguments, so a call reaches only
    its own user's data."""
    user_id = request_context.user_id.get()
    if user_id is None:
        raise RuntimeError("This tool needs a signed-in caller: a chat turn, or an API token over MCP.")
    return user_id


def call_source() -> Literal["agent", "mcp"]:
    """Where a call came from: a chat turn sets conversation_id (run_turn); an
    MCP call doesn't."""
    return "agent" if request_context.conversation_id.get() is not None else "mcp"


async def run_tool(tool: Tool, args: dict[str, Any]) -> ToolResult:
    """Run a tool. A failure comes back as a result, never an exception, so the
    next decision can see it and try something else. Bad arguments fail the same
    way. Stop still passes through: cancellation isn't an Exception."""
    try:
        return ToolResult(ok=True, content=await tool.run(**args))
    except Exception as exc:
        logger.exception("tool %s failed", tool.name)
        return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")

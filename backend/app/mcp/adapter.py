"""Virgil `Tool`s as an MCP server. See docs/specs/"MCP Server.md" §4.1.

Generic on purpose: a list of `Tool`s in, an MCP server out. Nothing here knows
which tools Virgil exposes (app/mcp/tools.py does), so another service built on
the same `Tool` shape could serve its own list the same way.
"""

import json
import time
from typing import Any

from mcp import types
from mcp.server import Server, ServerRequestContext

from app.event_log import record_event
from app.tools.base import Tool, run_tool


def build_server(name: str, tools: list[Tool], *, instructions: str | None = None) -> Server:
    """An MCP server that lists `tools` and runs them through `run_tool`.

    Refuses a mutating tool: nothing over MCP changes anything until Phase 4's
    propose → approve → act exists (MCP Server.md §5)."""
    mutating = [t.name for t in tools if t.mutating]
    if mutating:
        raise ValueError(f"MCP tools must be read-only; mutating: {', '.join(mutating)}")
    by_name = {t.name: t for t in tools}
    if len(by_name) != len(tools):
        raise ValueError("MCP tool names must be unique")

    listed = types.ListToolsResult(
        tools=[
            types.Tool(
                name=t.name,
                description=t.description,
                # Passed as is: the same schema the local model sees.
                input_schema=t.args_schema,
                annotations=types.ToolAnnotations(read_only_hint=True, open_world_hint=t.provenance == "web"),
            )
            for t in tools
        ]
    )

    async def list_tools(ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        return listed

    async def call_tool(ctx: ServerRequestContext[Any], params: types.CallToolRequestParams) -> types.CallToolResult:
        tool = by_name.get(params.name)
        if tool is None:
            return _error(f"Unknown tool: {params.name}")
        started = time.monotonic()
        # Same path as an agent's call: a failure (bad arguments included) comes
        # back as ok=False with the error text, never an exception.
        result = await run_tool(tool, params.arguments or {})
        # Never the arguments, nor the error text, which can quote them: task
        # changes are kept in task_changes, and nothing else needs keeping (§7).
        # The client is the HTTP User-Agent: stateless calls don't carry the
        # MCP handshake's clientInfo.
        request = getattr(ctx, "request", None)
        record_event(
            "mcp.call",
            tool=tool.name,
            status="ok" if result.ok else "error",
            ms=round((time.monotonic() - started) * 1000),
            client=(request.headers.get("user-agent", "") if request is not None else "")[:100],
        )
        if not result.ok:
            return _error(result.error or "The tool failed")
        content = result.content or {}
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(content, default=str))],
            structured_content=content,
        )

    return Server(name, instructions=instructions, on_list_tools=list_tools, on_call_tool=call_tool)


def _error(text: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=True)

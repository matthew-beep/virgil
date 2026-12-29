"""The MCP adapter (MCP Server.md §4.1): Virgil `Tool`s listed and run over MCP,
through an in-process client, so no server or network is needed."""

import asyncio

import pytest
from mcp import Client

from app.mcp.adapter import build_server
from app.tools.base import Tool

SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}},
    "required": ["name"],
    "additionalProperties": False,
}


async def _greet(name: str) -> dict:
    return {"greeting": f"hi {name}"}


async def _broken() -> dict:
    raise RuntimeError("database unreachable")


def _tool(name="greet", run=_greet, mutating=False, schema=SCHEMA) -> Tool:
    return Tool(name=name, description=f"{name} things", args_schema=schema, run=run, mutating=mutating, provenance="observed")


EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}


def _with_client(tools, body):
    async def go():
        async with Client(build_server("test", tools)) as client:
            return await body(client)

    return asyncio.run(go())


def test_lists_each_tool_with_its_schema_as_is():
    async def body(client):
        return (await client.list_tools()).tools

    (listed,) = _with_client([_tool()], body)
    assert listed.name == "greet"
    assert listed.description == "greet things"
    assert listed.input_schema == SCHEMA
    assert listed.annotations.read_only_hint is True


def test_call_returns_the_tools_result():
    async def body(client):
        return await client.call_tool("greet", {"name": "virgil"})

    result = _with_client([_tool()], body)
    assert not result.is_error
    assert result.structured_content == {"greeting": "hi virgil"}
    assert '"hi virgil"' in result.content[0].text


def test_a_failing_tool_is_a_tool_error_with_its_text():
    async def body(client):
        return await client.call_tool("broken", {})

    result = _with_client([_tool("broken", _broken, schema=EMPTY)], body)
    assert result.is_error
    assert "RuntimeError: database unreachable" in result.content[0].text


def test_bad_arguments_are_a_tool_error():
    async def body(client):
        return await client.call_tool("greet", {"nme": "typo"})

    assert _with_client([_tool()], body).is_error


def test_an_unknown_tool_is_a_tool_error():
    async def body(client):
        return await client.call_tool("nope", {})

    result = _with_client([_tool()], body)
    assert result.is_error
    assert "Unknown tool: nope" in result.content[0].text


def test_a_mutating_tool_stops_the_server_being_built():
    with pytest.raises(ValueError, match="mutating: wipe"):
        build_server("test", [_tool(), _tool("wipe", mutating=True)])
    # Naming another tool as a write doesn't let this one through.
    with pytest.raises(ValueError, match="mutating: wipe"):
        build_server("test", [_tool("wipe", mutating=True)], write_tools=frozenset({"other"}))


def test_a_named_write_tool_is_served_and_not_marked_read_only():
    async def body(client):
        return {t.name: t.annotations for t in (await client.list_tools()).tools}

    async def go():
        server = build_server("test", [_tool(), _tool("save", mutating=True)], write_tools=frozenset({"save"}))
        async with Client(server) as client:
            return await body(client)

    listed = asyncio.run(go())
    assert listed["greet"].read_only_hint is True
    assert listed["save"].read_only_hint is False
    assert listed["save"].destructive_hint is False


def test_virgils_mcp_writes_are_only_the_named_task_and_diagram_tools():
    from app.mcp.tools import MCP_TOOLS, MCP_WRITE_TOOLS

    assert MCP_WRITE_TOOLS == {"create_tasks", "update_task", "create_diagram", "edit_diagram"}
    assert {t.name for t in MCP_TOOLS if t.mutating} == MCP_WRITE_TOOLS


def test_only_the_tasks_and_diagrams_agents_get_the_write_tools():
    from app.agents import AGENTS
    from app.mcp.tools import MCP_WRITE_TOOLS

    for agent in AGENTS.values():
        if agent.name in ("tasks_agent", "diagrams_agent"):
            continue
        for tool in agent.tools:
            assert tool.name not in MCP_WRITE_TOOLS and not tool.mutating, f"{agent.name} lists {tool.name}"


def test_virgils_mcp_tool_schemas_are_objects_with_known_required_args():
    from app.mcp.tools import MCP_TOOLS

    for tool in MCP_TOOLS:
        schema = tool.args_schema
        assert schema["type"] == "object", tool.name
        assert set(schema.get("required", [])) <= set(schema.get("properties", {})), tool.name

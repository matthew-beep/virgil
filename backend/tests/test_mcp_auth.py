"""McpAuth (MCP Server.md §6) and the mcp.call event (§7).

No database: the token lookup is a stand-in. The real lookup is tested in
tests/test_api_tokens.py. The end-to-end test sends real HTTP requests through
McpAuth and the MCP SDK's stateless session manager, to check that a tool sees
the token's user (the SDK runs each call in a task of its own, §3).
"""

import asyncio
import json
import uuid

import httpx
import pytest
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager

from app import request_context
from app.mcp import adapter, auth
from app.mcp.adapter import build_server
from app.mcp.auth import McpAuth, bearer_token
from app.tools.base import Tool

USER = uuid.uuid4()
GOOD = "vgl_good-token"


async def _lookup(token):
    return USER if token == GOOD else None


async def _broken_lookup(token):
    raise OSError("postgres unreachable")


async def _whoami() -> dict:
    return {"user_id": str(request_context.user_id.get())}


async def _echo(secret: str) -> dict:
    return {"len": len(secret)}


def _tool(name, run, schema):
    return Tool(name=name, description=name, args_schema=schema, run=run, mutating=False, provenance="observed")


TOOLS = [
    _tool("whoami", _whoami, {"type": "object", "properties": {}, "additionalProperties": False}),
    _tool(
        "echo",
        _echo,
        {"type": "object", "properties": {"secret": {"type": "string"}}, "required": ["secret"], "additionalProperties": False},
    ),
]


@pytest.fixture
def events(monkeypatch):
    seen = []

    def record(kind, level="info", **data):
        seen.append({"kind": kind, "level": level, **data})

    monkeypatch.setattr(auth, "record_event", record)
    monkeypatch.setattr(adapter, "record_event", record)
    return seen


def _call(body, token=GOOD, lookup=_lookup, user_agent="claude-code/9.9"):
    """POST each JSON-RPC body to a real stateless MCP server behind McpAuth."""

    async def go():
        manager = StreamableHTTPSessionManager(app=build_server("test", TOOLS), stateless=True, json_response=True)
        app = McpAuth(StreamableHTTPASGIApp(manager), lookup=lookup)
        headers = {"accept": "application/json, text/event-stream", "user-agent": user_agent}
        if token is not None:
            headers["authorization"] = f"Bearer {token}"
        async with manager.run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
                return await client.post("/", json=body, headers=headers)

    return asyncio.run(go())


def _tool_call(name, arguments=None):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}}


def _result(response):
    return response.json()["result"]


def test_bearer_token_is_read_from_the_header():
    def scope(value):
        return {"headers": [(b"authorization", value.encode())]}

    assert bearer_token(scope("Bearer vgl_x")) == "vgl_x"
    assert bearer_token(scope("bearer   vgl_x ")) == "vgl_x"
    assert bearer_token(scope("Basic dXNlcg==")) == ""
    assert bearer_token({"headers": []}) == ""


def test_no_token_is_401(events):
    response = _call(_tool_call("whoami"), token=None)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert events == [{"kind": "mcp.rejected", "level": "warning", "reason": "missing", "client": "claude-code/9.9"}]


def test_an_unknown_or_revoked_token_is_401_and_never_recorded(events):
    response = _call(_tool_call("whoami"), token="vgl_wrong-token")
    assert response.status_code == 401
    assert [e["reason"] for e in events] == ["unknown"]
    assert "vgl_wrong-token" not in json.dumps(events)


def test_a_failed_lookup_is_503_and_lets_nothing_through(events):
    response = _call(_tool_call("whoami"), lookup=_broken_lookup)
    assert response.status_code == 503
    assert [e["reason"] for e in events] == ["unchecked"]
    assert not any(e["kind"] == "mcp.call" for e in events)


def test_a_tool_sees_the_tokens_user(events):
    response = _call(_tool_call("whoami"))
    assert response.status_code == 200
    assert _result(response)["structuredContent"] == {"user_id": str(USER)}


def test_mcp_call_holds_no_arguments(events):
    response = _call(_tool_call("echo", {"secret": "do-not-log-me"}))
    assert _result(response)["structuredContent"] == {"len": 13}
    [call] = [e for e in events if e["kind"] == "mcp.call"]
    assert call["tool"] == "echo" and call["status"] == "ok" and call["client"] == "claude-code/9.9"
    assert isinstance(call["ms"], int)
    assert "do-not-log-me" not in json.dumps(events)


def test_a_failed_call_records_error_without_its_text(events):
    response = _call(_tool_call("echo", {"wrong": "do-not-log-me"}))
    assert _result(response)["isError"] is True
    [call] = [e for e in events if e["kind"] == "mcp.call"]
    assert call["status"] == "error"
    assert "do-not-log-me" not in json.dumps(events)

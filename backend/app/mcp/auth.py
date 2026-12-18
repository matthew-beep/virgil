"""McpAuth: who is calling /api/mcp. See docs/specs/"MCP Server.md" §3, §6.

The MCP route is a raw ASGI app, so FastAPI's `CurrentUserId` never runs for
it. This layer does that job instead: it reads `Authorization: Bearer <token>`,
looks the token up in `api_tokens`, and sets `request_context.user_id` to its
user before the MCP server sees the request. Missing, unknown or revoked is 401.

It records `mcp.rejected` with the reason, never the token.
"""

import json
import logging
import uuid
from collections.abc import Awaitable, Callable

from starlette.types import ASGIApp, Receive, Scope, Send

from app import api_tokens, db, request_context
from app.event_log import record_event

logger = logging.getLogger("virgil.mcp")

Lookup = Callable[[str], Awaitable[uuid.UUID | None]]


async def _lookup(token: str) -> uuid.UUID | None:
    return await api_tokens.user_for_token(db.get_sessionmaker(), token)


def _header(scope: Scope, name: bytes) -> str:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return value.decode("latin-1")
    return ""


def bearer_token(scope: Scope) -> str:
    """The token from `Authorization: Bearer <token>`, or "" if there isn't one."""
    scheme, _, token = _header(scope, b"authorization").strip().partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


class McpAuth:
    def __init__(self, app: ASGIApp, lookup: Lookup = _lookup) -> None:
        self.app = app
        self.lookup = lookup

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        client = _header(scope, b"user-agent")[:100]
        token = bearer_token(scope)
        if not token:
            return await self._reject(send, 401, "missing", client, "Send Authorization: Bearer <token>.")
        try:
            user_id = await self.lookup(token)
        except Exception as exc:  # Postgres unreachable: say so, but never let the call through
            logger.warning("couldn't check an MCP token: %s", type(exc).__name__)
            return await self._reject(send, 503, "unchecked", client, "Couldn't check the token right now.")
        if user_id is None:
            return await self._reject(send, 401, "unknown", client, "Unknown or revoked token.")
        # Read by the tools (through request_context) and by every event this
        # call records. The SDK runs the call in a task started from here, which
        # copies this context; tests/test_mcp_auth.py checks it stays so.
        request_context.user_id.set(user_id)
        await self.app(scope, receive, send)

    async def _reject(self, send: Send, status: int, reason: str, client: str, message: str) -> None:
        record_event("mcp.rejected", "warning", reason=reason, client=client)
        headers = [(b"content-type", b"application/json")]
        if status == 401:
            headers.append((b"www-authenticate", b"Bearer"))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": json.dumps({"detail": message}).encode()})

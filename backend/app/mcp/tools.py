"""The tools Virgil serves over MCP: hand-picked, the one list (MCP Server.md §4).

Every entry must be read-only; app/mcp/adapter.py refuses to build otherwise.
"""

from app.tools import services

MCP_TOOLS = [*services.TOOLS]

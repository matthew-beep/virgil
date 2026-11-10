"""Read-only web tools for web_search_agent. See docs/specs/agents/"Web Search Agent.md"."""

from app.tools.web import search

TOOLS = [*search.TOOLS]

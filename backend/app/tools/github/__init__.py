"""Read-only GitHub tools for github_agent. See docs/specs/agents/"GitHub Agent.md"."""

from app.tools.github import changes, code

TOOLS = [*code.TOOLS, *changes.TOOLS]

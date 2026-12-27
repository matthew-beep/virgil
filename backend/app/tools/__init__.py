"""Every tool, by name. To add one, define it in the file for what it touches and
add that file's TOOLS here. Which agents may use it is set on each agent."""

from app.tools import diagrams, github, observability, services, sources, tasks, vision, web
from app.tools.base import Tool, ToolResult, run_tool

TOOLS: dict[str, Tool] = {tool.name: tool for tool in [*services.TOOLS, *github.TOOLS, *web.TOOLS, *sources.TOOLS, *vision.TOOLS, *tasks.TOOLS, *diagrams.TOOLS, *observability.TOOLS]}

__all__ = ["TOOLS", "Tool", "ToolResult", "run_tool"]

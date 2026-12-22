"""The tools Virgil serves over MCP: hand-picked, the one list (MCP Server.md §4).

Every entry is read-only except those named in MCP_WRITE_TOOLS (§5);
app/mcp/adapter.py refuses to build otherwise. Adding a name there is a
decision for the spec first, not a side effect of adding a tool.
"""

from app.tools import diagrams, services, tasks

MCP_TOOLS = [*services.TOOLS, *tasks.TOOLS, *diagrams.TOOLS]

# The task tools' writes touch only the caller's own list, delete nothing, and
# leave the old values in task_changes (MCP Server.md §5, decided Dec 14, 2026).
# The diagram tools' writes touch only the caller's own diagrams, and in slice 0
# those live in memory only (Diagrams.md §6.1, decided Dec 21, 2026).
MCP_WRITE_TOOLS = frozenset({"create_tasks", "update_task", "create_diagram", "edit_diagram"})

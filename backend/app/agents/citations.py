"""Pages an agent's findings cite, matched by code to pages its tools read.

A tool that reads something citable declares how (Tool.citation). When it
succeeds, the loop gives the page a number for the turn and adds it to the
result as `cite_as`, so the agent cites it as [n]. When the agent finishes,
each [n] in its findings is matched to a page it read; one that matches nothing
is flagged and shown nowhere. The list under the reply is built from these, so
no model ever writes a link the user sees. See docs/specs/agents/"Web Search
Agent.md" §6.1, and excerpts.py for the same idea with code.
"""

import logging
import re
from typing import TYPE_CHECKING, Any

from app.tools import Tool, ToolResult

if TYPE_CHECKING:
    from app.agents.steps import Steps

logger = logging.getLogger("virgil.citations")

# [3] or [1, 4]. Footnotes ([^1]) and words in brackets aren't citations.
CITE = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")


def citation_for(tool: Tool, result: ToolResult, steps: "Steps") -> ToolResult:
    """The result with its page numbered for the turn, if the tool read one."""
    if tool.citation is None or not result.ok or not result.content:
        return result
    try:
        page = tool.citation(result.content)
    except Exception:
        # A citation is a nicety: a tool that can't describe its result still
        # returns it, just without a number.
        logger.exception("citation for %s failed", tool.name)
        return result
    if not page or not page.get("url"):
        return result
    n = steps.citation_number(page["url"])
    return ToolResult(
        ok=True,
        # First, so it's the first thing the agent sees and survives a trim.
        content={"cite_as": n, **result.content},
        citation={"n": n, "url": page["url"], "title": page.get("title"), "date": page.get("date")},
    )


def find_numbers(text: str) -> list[int]:
    """Each [n] in `text`, in order, without repeats."""
    seen: list[int] = []
    for match in CITE.finditer(text):
        for part in match.group(1).split(","):
            n = int(part)
            if n not in seen:
                seen.append(n)
    return seen


def attach_citations(text: str, results: list[tuple[Any, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """The pages `text` cites, by number, and the citations that match no page
    these results read ("[n]")."""
    read: dict[int, dict[str, Any]] = {}
    for _, result in results:
        if result.ok and (page := getattr(result, "citation", None)):
            read.setdefault(page["n"], page)
    cited: list[dict[str, Any]] = []
    unchecked: list[str] = []
    for n in find_numbers(text):
        if n in read:
            cited.append(read[n])
        else:
            unchecked.append(f"[{n}]")
    return sorted(cited, key=lambda page: page["n"]), unchecked


def citations_block(citations: list[dict[str, Any]]) -> str:
    """The cited pages as the reply's prompt carries them, with how to use them:
    the user sees them as a numbered list under the reply."""
    if not citations:
        return ""
    lines = [
        "The pages these findings cite. They're listed under your reply with these numbers. "
        "Put a page's [n] after the facts that come from it, and don't write their URLs or a "
        "sources list yourself."
    ]
    for page in citations:
        title = page.get("title") or page["url"]
        date = f" ({page['date']})" if page.get("date") else ""
        lines.append(f"[{page['n']}] {title} — {page['url']}{date}")
    return "\n".join(lines)

"""Pages are numbered per turn as tools read them, and findings' [n] are matched
to pages actually read, and nothing else. See app/agents/citations.py."""

import asyncio
import uuid
from types import SimpleNamespace

from app.agents import citations
from app.agents.base import Agent, Findings, ToolCall, _run_call
from app.agents.orchestrator import Evidence
from app.agents.steps import Steps
from app.tools import Tool, ToolResult


class _Steps(Steps):
    async def save(self, step, latency_ms):  # no database
        self._round += 1


def _steps() -> _Steps:
    return _Steps(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), 0)


def _tool(name="read", citation=lambda r: {"url": r["url"], "title": r.get("title"), "date": None}):
    async def run(url, fail=False):
        if fail:
            raise ValueError("nope")
        return {"url": url, "title": f"Title of {url}", "text": "..."}

    return Tool(
        name=name, description="", args_schema={}, run=run, mutating=False, provenance="web", citation=citation,
    )


def _run(tool, steps, **args):
    agent = Agent(name="a", description="", tools=[tool], instructions="x")
    result, _ = asyncio.run(_run_call(agent, {tool.name: tool}, ToolCall(tool.name, args), steps))
    return result


def test_pages_are_numbered_per_turn_and_keep_their_number():
    steps, tool = _steps(), _tool()
    a = _run(tool, steps, url="https://a.example/")
    b = _run(tool, steps, url="https://b.example/")
    again = _run(tool, steps, url="https://a.example/")
    assert (a.citation["n"], b.citation["n"], again.citation["n"]) == (1, 2, 1)
    # The agent sees the number, first.
    assert list(a.content)[0] == "cite_as" and a.content["cite_as"] == 1
    assert a.citation == {"n": 1, "url": "https://a.example/", "title": "Title of https://a.example/", "date": None}


def test_tools_without_citation_and_failures_get_no_number():
    steps = _steps()
    plain = _run(_tool(citation=None), steps, url="https://a.example/")
    failed = _run(_tool(), steps, url="https://b.example/", fail=True)
    assert plain.citation is None and "cite_as" not in plain.content
    assert failed.citation is None and not failed.ok
    # Neither used up a number.
    assert _run(_tool(), steps, url="https://c.example/").citation["n"] == 1


def test_a_broken_citation_function_still_returns_the_result():
    result = _run(_tool(citation=lambda r: r["missing"]), _steps(), url="https://a.example/")
    assert result.ok and result.citation is None


def test_finds_numbers_in_order_without_repeats():
    assert citations.find_numbers("A [2], B [1, 3] and C [2][4].") == [2, 1, 3, 4]
    # Footnotes, words and markdown checkboxes aren't citations.
    assert citations.find_numbers("x[^1] [see] [ ] [x]") == []


def _read(n, url):
    page = {"n": n, "url": url, "title": None, "date": None}
    return (SimpleNamespace(name="fetch_page"), ToolResult(ok=True, content={"cite_as": n}, citation=page))


def test_only_cited_pages_that_were_read_are_kept():
    results = [_read(1, "https://a/"), _read(2, "https://b/"), _read(3, "https://c/")]
    cited, unchecked = citations.attach_citations("Fact [3]. Other [1]. Made up [9].", results)
    assert [p["n"] for p in cited] == [1, 3]
    assert unchecked == ["[9]"]


def test_reply_gets_the_cited_pages():
    page = {"n": 2, "url": "https://nextjs.org/blog/next-16-4", "title": "Next.js 16.4", "date": "2026-10-06"}
    evidence = Evidence(findings=[Findings(agent="web_search_agent", results=[], text="16.4 [2]", citations=[page])])
    text = evidence.text()
    assert "[2] Next.js 16.4 — https://nextjs.org/blog/next-16-4 (2026-10-06)" in text
    assert citations.citations_block([]) == ""

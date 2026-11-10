"""web_search: the web through SearXNG on central, as numbered results. See
docs/specs/agents/"Web Search Agent.md" §3 and §5.1.

web_search() fetches; shape_results() keeps what the model needs and is what the
tests cover (tests/test_web_search.py). SearXNG is the only backend: swapping
it changes _searxng and nothing else.
"""

from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import get_settings
from app.tools.base import Tool

COUNT_DEFAULT = 8
COUNT_MAX = 15
SNIPPET_MAX_CHARS = 300
TIMEOUT_S = 10
RECENCY = ("day", "week", "month", "year")

_client: httpx.AsyncClient | None = None


class WebError(Exception):
    """A failure, worded for the model that called the tool."""


def get_client() -> httpx.AsyncClient:
    # One client for every search, so the connection to central is reused.
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=TIMEOUT_S)
    return _client


async def web_search(query: str, count: int = COUNT_DEFAULT, recency: str | None = None) -> dict[str, Any]:
    query = query.strip()
    if not query:
        raise WebError("query is empty")
    if recency is not None and recency not in RECENCY:
        raise WebError(f"recency is one of {', '.join(RECENCY)}")
    data = await _searxng(query, recency)
    return shape_results(query, data, max(1, min(int(count), COUNT_MAX)))


async def _searxng(query: str, recency: str | None) -> dict[str, Any]:
    base = get_settings().searxng_url.rstrip("/")
    if not base:
        raise WebError("Web search isn't set up: SEARXNG_URL is blank")
    params = {"q": query, "format": "json"}
    if recency:
        params["time_range"] = recency
    try:
        resp = await get_client().get(f"{base}/search", params=params)
    except httpx.TimeoutException:
        raise WebError(f"SearXNG didn't answer in {TIMEOUT_S} s") from None
    except httpx.HTTPError as exc:
        raise WebError(f"Couldn't reach SearXNG: {type(exc).__name__}") from None
    if message := error_message(resp.status_code):
        raise WebError(message)
    return resp.json()


def error_message(status: int) -> str | None:
    if status < 400:
        return None
    if status == 403:
        return "SearXNG answered 403: is the json format enabled in its settings.yml?"
    if status == 429:
        return "SearXNG answered 429: its limiter is on; it should be off for this private instance"
    return f"SearXNG error {status}"


def shape_results(query: str, data: dict[str, Any], count: int) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in data.get("results", []):
        url = r.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        entry: dict[str, Any] = {
            "n": len(results) + 1,
            "title": (r.get("title") or "").strip(),
            "url": url,
            "site": (urlsplit(url).hostname or "").removeprefix("www."),
            "snippet": _cut((r.get("content") or "").strip(), SNIPPET_MAX_CHARS),
        }
        if date := r.get("publishedDate"):
            entry["date"] = date[:10]  # the day is what questions need
        results.append(entry)
        if len(results) == count:
            break
    out: dict[str, Any] = {"query": query, "results": results}
    if not results:
        out["note"] = "Nothing found: try fewer or different words, or drop recency"
    return out


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


TOOLS = [
    Tool(
        name="web_search",
        description=(
            "Search the web. Results are numbered titles, URLs and short snippets: not enough to answer from, "
            "so read the best pages with fetch_page. Search for the thing itself in a few words ('Next.js 16 release notes'), "
            "not a sentence. Use recency for news, releases and anything recent."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "A few words naming what you're looking for"},
                "count": {"type": "integer", "minimum": 1, "maximum": COUNT_MAX},
                "recency": {
                    "type": "string",
                    "enum": list(RECENCY),
                    "description": "Only results from the last day, week, month or year",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        run=web_search,
        mutating=False,
        provenance="web",
    ),
]

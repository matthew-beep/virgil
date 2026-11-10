"""web_search's shaping and errors, on hand-made SearXNG responses: no network.
See docs/specs/agents/"Web Search Agent.md" §5.1."""

import asyncio

import pytest

from app.tools.web import search


def _result(n, **extra):
    return {"title": f"Title {n}", "url": f"https://www.example{n}.com/page", "content": f"Snippet {n}", **extra}


def test_results_are_numbered_and_shaped():
    data = {"results": [_result(1, publishedDate="2026-11-08T12:00:00"), _result(2)]}
    out = search.shape_results("q", data, 8)
    assert out["results"][0] == {
        "n": 1,
        "title": "Title 1",
        "url": "https://www.example1.com/page",
        "site": "example1.com",
        "snippet": "Snippet 1",
        "date": "2026-11-08",
    }
    assert out["results"][1]["n"] == 2
    assert "date" not in out["results"][1]


def test_count_caps_results():
    out = search.shape_results("q", {"results": [_result(n) for n in range(20)]}, 5)
    assert [r["n"] for r in out["results"]] == [1, 2, 3, 4, 5]


def test_duplicates_and_url_less_results_are_dropped():
    data = {"results": [_result(1), _result(1), {"title": "no url"}, _result(2)]}
    out = search.shape_results("q", data, 8)
    assert [r["site"] for r in out["results"]] == ["example1.com", "example2.com"]


def test_long_snippets_are_cut():
    out = search.shape_results("q", {"results": [_result(1, content="x" * 1000)]}, 8)
    snippet = out["results"][0]["snippet"]
    assert snippet.endswith(" …")
    assert len(snippet) <= search.SNIPPET_MAX_CHARS + 2


def test_no_results_says_what_to_try():
    out = search.shape_results("q", {"results": []}, 8)
    assert out["results"] == []
    assert "try fewer or different words" in out["note"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, None),
        (403, "SearXNG answered 403: is the json format enabled in its settings.yml?"),
        (429, "SearXNG answered 429: its limiter is on; it should be off for this private instance"),
        (502, "SearXNG error 502"),
    ],
)
def test_error_messages(status, expected):
    assert search.error_message(status) == expected


@pytest.mark.parametrize(("kwargs", "match"), [({"query": "  "}, "empty"), ({"query": "x", "recency": "hour"}, "recency")])
def test_bad_arguments_are_refused(kwargs, match):
    with pytest.raises(search.WebError, match=match):
        asyncio.run(search.web_search(**kwargs))

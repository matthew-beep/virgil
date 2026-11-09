"""Citations become exact excerpts from what get_file returned, and nothing else.
See app/agents/excerpts.py."""

from types import SimpleNamespace

from app.agents import excerpts
from app.tools.github.code import slice_lines

FILE = "\n".join(f"line {n}" for n in range(1, 201))


def _get_file(path, start, end, repo="o/r", text=FILE):
    content = {"repo": repo, "path": path, "ref": "default branch", **slice_lines(text, start, end)}
    return (SimpleNamespace(name="get_file"), SimpleNamespace(ok=True, content=content))


def test_finds_citations_in_order_without_repeats():
    text = "See [[a/b.py:10-20]] and [[a/b.py:30]] and again `a/b.py:10-20`, plus a/c.tsx:7–9."
    assert excerpts.find_citations(text) == [("a/b.py", 10, 20), ("a/b.py", 30, 30), ("a/c.tsx", 7, 9)]
    assert excerpts.find_citations("[[c.py:5-3]]") == [("c.py", 3, 5)]
    # Times, ratios and versions aren't files.
    assert excerpts.find_citations("at 10:30, ratio 3:2, python3.14") == []


def test_excerpt_is_exactly_the_fetched_lines():
    found, unchecked = excerpts.attach_excerpts("It's here [[src/x.py:12-14]].", [_get_file("src/x.py", 1, 50)])
    assert unchecked == []
    assert found == [
        {"repo": "o/r", "path": "src/x.py", "ref": "default branch", "start": 12, "end": 14,
         "code": "line 12\nline 13\nline 14", "cut": False}
    ]


def test_lines_keep_their_indentation():
    code = "def f():\n    return 1\n"
    found, _ = excerpts.attach_excerpts("[[f.py:1-2]]", [_get_file("f.py", 1, 2, text=code)])
    assert found[0]["code"] == "def f():\n    return 1"


def test_ranges_read_in_parts_are_joined():
    results = [_get_file("x.py", 1, 10), _get_file("x.py", 11, 20)]
    found, _ = excerpts.attach_excerpts("[[x.py:8-13]]", results)
    assert (found[0]["start"], found[0]["end"]) == (8, 13)


def test_unfetched_lines_are_unchecked_not_invented():
    found, unchecked = excerpts.attach_excerpts(
        "[[x.py:100-110]] and [[nope.py:1-3]]", [_get_file("x.py", 1, 50)]
    )
    assert found == []
    assert unchecked == ["x.py:100-110", "nope.py:1-3"]


def test_partly_fetched_range_is_cut_to_what_was_fetched():
    found, _ = excerpts.attach_excerpts("[[x.py:45-60]]", [_get_file("x.py", 1, 50)])
    assert (found[0]["start"], found[0]["end"], found[0]["cut"]) == (45, 50, True)


def test_path_with_the_repo_in_front_or_just_the_name_still_matches():
    found, _ = excerpts.attach_excerpts("[[o/r/src/x.py:2-3]]", [_get_file("src/x.py", 1, 5)])
    assert found[0]["path"] == "src/x.py"
    found, _ = excerpts.attach_excerpts("[[x.py:2-3]]", [_get_file("src/x.py", 1, 5)])
    assert found[0]["path"] == "src/x.py"


def test_a_range_inside_one_already_shown_is_skipped():
    found, _ = excerpts.attach_excerpts("[[x.py:10-40]] then [[x.py:15-20]]", [_get_file("x.py", 1, 50)])
    assert [(e["start"], e["end"]) for e in found] == [(10, 40)]


def test_limits_on_count_and_lines():
    results = [_get_file("x.py", 1, 200)]
    text = " ".join(f"[[x.py:{n * 10 + 1}-{n * 10 + 5}]]" for n in range(6))
    found, _ = excerpts.attach_excerpts(text, results)
    assert len(found) == excerpts.MAX_EXCERPTS

    found, _ = excerpts.attach_excerpts("[[x.py:1-200]]", results)
    assert found[0]["end"] - found[0]["start"] + 1 == excerpts.MAX_EXCERPT_LINES
    assert found[0]["cut"]


def test_failed_and_other_tool_results_are_ignored():
    failed = (SimpleNamespace(name="get_file"), SimpleNamespace(ok=False, content=None))
    other = (SimpleNamespace(name="search_code"), SimpleNamespace(ok=True, content={"matches": "x.py:3: line 3"}))
    found, unchecked = excerpts.attach_excerpts("[[x.py:3]]", [failed, other])
    assert found == [] and unchecked == ["x.py:3"]


def test_evidence_block_numbers_the_lines_and_says_not_to_reprint():
    found, _ = excerpts.attach_excerpts("[[x.py:9-10]]", [_get_file("x.py", 1, 20)])
    block = excerpts.evidence_block(found)
    assert "don't reprint it" in block
    assert "[o/r x.py:9-10]\n 9  line 9\n10  line 10" in block
    assert excerpts.evidence_block([]) == ""

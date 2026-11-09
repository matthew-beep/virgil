"""Exact code for an agent's citations, copied by code, never retyped by a model.

A model-loop agent cites code as [[path:start-end]] (or `path:start-end`)
instead of reprinting it.
Each citation is filled from the get_file results of the same run: the lines
GitHub returned, as they are. A citation of lines it never fetched stays in its
text but gets no excerpt. See docs/specs/agents/"GitHub Agent.md" §5.1.
"""

import re
from typing import Any

# What the reply and the page show at most, so the reply's prompt stays small.
MAX_EXCERPTS = 4
MAX_EXCERPT_LINES = 150

# backend/app/turns.py:162-210 or :162, bare, in backticks or in [[...]]. The
# agent is asked for [[...]] but often writes backticks. Matching loosely is
# safe: an excerpt only ever comes from lines get_file actually returned.
CITATION = re.compile(r"(?<![\w./-])([\w./-]+\.[A-Za-z0-9]+):(\d+)(?:\s*[-–]\s*(\d+))?")

# A get_file line: right-aligned number, two spaces, the text.
_NUMBERED = re.compile(r"^\s*(\d+)  (.*)$")


def find_citations(text: str) -> list[tuple[str, int, int]]:
    """(path, start, end) for each citation, in order, without repeats."""
    seen: list[tuple[str, int, int]] = []
    for match in CITATION.finditer(text):
        start = int(match.group(2))
        end = int(match.group(3) or start)
        cite = (match.group(1).strip("/"), min(start, end), max(start, end))
        if cite not in seen:
            seen.append(cite)
    return seen


def fetched_lines(results: list[tuple[Any, Any]]) -> dict[tuple[str, str, str], dict[int, str]]:
    """Every line get_file returned in this run, by (repo, path, ref), merged
    across calls: an agent often reads one file in several ranges."""
    files: dict[tuple[str, str, str], dict[int, str]] = {}
    for call, result in results:
        if call.name != "get_file" or not result.ok or not result.content:
            continue
        content = result.content
        key = (content.get("repo", ""), content.get("path", ""), content.get("ref", ""))
        lines = files.setdefault(key, {})
        for line in content.get("lines", "").splitlines():
            if match := _NUMBERED.match(line):
                lines[int(match.group(1))] = match.group(2)
    return files


def attach_excerpts(text: str, results: list[tuple[Any, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Excerpts for the citations in `text`, and the citations that couldn't be
    filled ("path:start-end"). An excerpt is the longest run of fetched lines
    from the cited start; a range only partly fetched is cut to what was."""
    files = fetched_lines(results)
    excerpts: list[dict[str, Any]] = []
    unchecked: list[str] = []
    budget = MAX_EXCERPT_LINES
    for path, start, end in find_citations(text):
        label = f"{path}:{start}-{end}" if end != start else f"{path}:{start}"
        match = _file_for(files, path)
        if match is None or start not in match[1]:
            unchecked.append(label)
            continue
        if len(excerpts) >= MAX_EXCERPTS or budget <= 0:
            # Real, but past the limit: not shown, not wrong.
            continue
        (repo, file_path, ref), lines = match
        if any(e["path"] == file_path and e["start"] <= start and end <= e["end"] for e in excerpts):
            # Already shown inside a larger excerpt.
            continue
        last = start
        while last + 1 <= end and last + 1 in lines and last + 1 - start < budget:
            last += 1
        excerpts.append(
            {
                "repo": repo,
                "path": file_path,
                "ref": ref,
                "start": start,
                "end": last,
                "code": "\n".join(lines[n] for n in range(start, last + 1)),
                # Asked for more than was fetched, or than fits.
                "cut": last < end,
            }
        )
        budget -= last - start + 1
    return excerpts, unchecked


def _file_for(
    files: dict[tuple[str, str, str], dict[int, str]], path: str
) -> tuple[tuple[str, str, str], dict[int, str]] | None:
    # The cited path may carry the repo in front ("matthew-beep/virgil/backend/…"),
    # or be just the end of it ("decision.py").
    for key, lines in reversed(list(files.items())):
        repo, file_path, _ = key
        if (
            path in (file_path, f"{repo}/{file_path}")
            or path.endswith("/" + file_path)
            or file_path.endswith("/" + path)
        ):
            return key, lines
    return None


def evidence_block(excerpts: list[dict[str, Any]]) -> str:
    """The excerpts as the reply's prompt carries them, numbered, with the
    instruction that matters: the user sees them already."""
    if not excerpts:
        return ""
    parts = [
        "The cited code, exactly as in the repo. It's shown to the user as code blocks "
        "under your reply: refer to it by path and line numbers, and don't reprint it."
    ]
    for e in excerpts:
        width = len(str(e["end"]))
        numbered = "\n".join(
            f"{n:>{width}}  {line}" for n, line in enumerate(e["code"].split("\n"), e["start"])
        )
        parts.append(f"[{e['repo']} {e['path']}:{e['start']}-{e['end']}]\n{numbered}")
    return "\n\n".join(parts)

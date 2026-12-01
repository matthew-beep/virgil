"""Tools for changes: list_commits, get_commit, compare. See
docs/specs/agents/"GitHub Agent.md" §4.2.

GitHub's list of commits carries no files (checked Nov 8, 2026), so what a
commit changed takes get_commit, and a range takes one compare.
"""

import asyncio
from typing import Any

from app.tools.base import Tool
from app.tools.github.client import full_name, get, url_part

COMMITS_MAX = 50
MESSAGE_MAX_CHARS = 2000
FILES_MAX = 100
# Patches: this many lines per file and in total, biggest changes first, and no
# more than PATCH_CHARS_TOTAL characters: prose diffs have long lines.
PATCH_LINES_PER_FILE = 80
PATCH_LINES_TOTAL = 400
PATCH_CHARS_TOTAL = 6000
PATCH_LINE_MAX_CHARS = 160

_STATUS = {"added": "A", "modified": "M", "removed": "D", "renamed": "R", "copied": "C", "changed": "T"}


# ---- list_branches ----


async def list_branches(repo: str) -> dict[str, Any]:
    name = full_name(repo)
    meta, branches = await asyncio.gather(
        get(f"/repos/{name}", what=name),
        get(f"/repos/{name}/branches", params={"per_page": 100}, what=name),
    )
    return shape_branches(branches, name, meta.get("default_branch"))


def shape_branches(data: list[dict[str, Any]], repo: str, default: str | None) -> dict[str, Any]:
    """One line per branch, the default first: name and short SHA of its tip."""
    ordered = sorted(data, key=lambda b: (b["name"] != default, b["name"]))
    lines = [f"{b['name']}  {b['commit']['sha'][:7]}" + ("  (default)" if b["name"] == default else "") for b in ordered]
    out: dict[str, Any] = {"repo": repo, "default_branch": default, "branches": "\n".join(lines), "count": len(data)}
    if len(data) >= 100:
        out["more"] = "Only the first 100 branches are listed"
    return out


# ---- list_commits ----


async def list_commits(
    repo: str,
    ref: str | None = None,
    since: str | None = None,
    until: str | None = None,
    path: str | None = None,
    author: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    name = full_name(repo)
    limit = max(1, min(int(limit), COMMITS_MAX))
    params = {
        "sha": ref,
        "since": _timestamp(since),
        "until": _timestamp(until),
        "path": path,
        "author": author,
        "per_page": limit,
    }
    data = await get(
        f"/repos/{name}/commits",
        params={k: v for k, v in params.items() if v},
        what=f"{name}" + (f" at {ref}" if ref else ""),
    )
    return shape_commits(data, name, ref, limit)


def shape_commits(data: list[dict[str, Any]], repo: str, ref: str | None, limit: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "repo": repo,
        "ref": ref or "default branch",
        "commits": "\n".join(_commit_line(c) for c in data),
        "count": len(data),
    }
    if data and data[-1].get("parents"):
        # For compare(<this>...<newest>), which then covers every commit listed.
        out["oldest_parent"] = data[-1]["parents"][0]["sha"][:7]
    if not data:
        out["note"] = "No commits match"
    elif len(data) >= limit:
        out["more"] = "There may be more: raise limit, or narrow with since, until or path"
    return out


# ---- get_commit ----


async def get_commit(repo: str, sha: str) -> dict[str, Any]:
    name = full_name(repo)
    data = await get(f"/repos/{name}/commits/{url_part(sha)}", what=f"Commit {sha} in {name}")
    return shape_commit(data, name)


def shape_commit(data: dict[str, Any], repo: str) -> dict[str, Any]:
    commit = data.get("commit", {})
    message = commit.get("message", "")
    out: dict[str, Any] = {
        "repo": repo,
        "sha": data["sha"][:7],
        "author": commit.get("author", {}).get("name"),
        "date": _minute(commit.get("author", {}).get("date")),
        "message": message[:MESSAGE_MAX_CHARS] + (" …" if len(message) > MESSAGE_MAX_CHARS else ""),
    }
    if stats := data.get("stats"):
        out["totals"] = f"+{stats.get('additions', 0)} -{stats.get('deletions', 0)} in {len(data.get('files', []))} files"
    return {**out, **shape_files(data.get("files", []))}


# ---- compare ----


async def compare(repo: str, base: str, head: str) -> dict[str, Any]:
    name = full_name(repo)
    data = await get(f"/repos/{name}/compare/{url_part(base, slashes=True)}...{url_part(head, slashes=True)}", what=f"{base}...{head} in {name}")
    return shape_compare(data, name, base, head)


def shape_compare(data: dict[str, Any], repo: str, base: str, head: str) -> dict[str, Any]:
    commits = data.get("commits", [])
    # GitHub lists them oldest first; newest first matches list_commits.
    shown = list(reversed(commits))[:COMMITS_MAX]
    out: dict[str, Any] = {
        "repo": repo,
        "base": base,
        "head": head,
        "status": data.get("status"),
        "ahead_by": data.get("ahead_by"),
        "behind_by": data.get("behind_by"),
        "commits": "\n".join(_commit_line(c) for c in shown),
    }
    if (total := data.get("total_commits", len(commits))) > len(shown):
        out["commits_more"] = f"{total - len(shown)} older commits not shown"
    out["note"] = compare_note(data.get("status"), data.get("ahead_by", 0), data.get("behind_by", 0), base, head)
    return {**out, **shape_files(data.get("files", []))}


def compare_note(status: str | None, ahead: int, behind: int, base: str, head: str) -> str:
    """What the counts mean, in words: a head with nothing new reads as an empty
    result otherwise, and the model goes looking elsewhere."""
    if status == "identical":
        return f"{base} and {head} are identical"
    if ahead == 0:
        return (
            f"{head} has no commits that {base} doesn't; {base} is {behind} commits ahead of it. "
            f"To see those, compare with base={head} and head={base}"
        )
    if behind:
        return f"{head} has {ahead} commits {base} doesn't, and is missing {behind} of {base}'s (they've diverged)"
    return f"{head} has {ahead} commits that {base} doesn't; these and their changes are listed"



# ---- shared ----


def shape_files(files: list[dict[str, Any]]) -> dict[str, Any]:
    """Each file's status and counts, then patches for the biggest changes, cut
    per file and in total. Binary files have no patch."""
    ranked = sorted(files, key=lambda f: f.get("changes", 0), reverse=True)
    listed = ranked[:FILES_MAX]
    lines = []
    for f in listed:
        status = _STATUS.get(f.get("status", ""), "?")
        name = f["filename"]
        if f.get("previous_filename"):
            name = f"{f['previous_filename']} → {name}"
        lines.append(f"{status} +{f.get('additions', 0)} -{f.get('deletions', 0)}  {name}")

    patches = []
    lines_left = PATCH_LINES_TOTAL
    chars_left = PATCH_CHARS_TOTAL
    left_out = 0
    for f in listed:
        patch = f.get("patch")
        if not patch:
            continue
        if lines_left <= 0 or chars_left <= 0:
            left_out += 1
            continue
        patch_lines = patch.splitlines()
        taken: list[str] = []
        for line in patch_lines[: min(PATCH_LINES_PER_FILE, lines_left)]:
            if len(line) > PATCH_LINE_MAX_CHARS:
                line = line[:PATCH_LINE_MAX_CHARS] + " …"
            if len(line) + 1 > chars_left:
                break
            taken.append(line)
            chars_left -= len(line) + 1
        if not taken:
            left_out += 1
            continue
        entry: dict[str, Any] = {"path": f["filename"], "patch": "\n".join(taken)}
        if len(taken) < len(patch_lines):
            entry["more"] = f"{len(patch_lines) - len(taken)} more patch lines: get_file to read the file itself"
        patches.append(entry)
        lines_left -= len(taken)

    out: dict[str, Any] = {"files": "\n".join(lines), "patches": patches}
    if len(files) > FILES_MAX:
        out["files_more"] = f"{len(files) - FILES_MAX} more files changed, not listed"
    if left_out:
        out["patches_left_out"] = f"{left_out} smaller files' patches not shown (patch limit reached)"
    return out


def _commit_line(c: dict[str, Any]) -> str:
    commit = c.get("commit", {})
    author = commit.get("author", {})
    subject = commit.get("message", "").split("\n", 1)[0][:120]
    return f"{c['sha'][:7]}  {_minute(author.get('date'))}  {author.get('name', '?')}: {subject}"


def _minute(iso: str | None) -> str | None:
    # "2026-11-08T23:30:53Z" → "2026-11-08 23:30" (UTC).
    return iso[:16].replace("T", " ") if iso else None


def _timestamp(value: str | None) -> str | None:
    # GitHub wants a full ISO 8601 time; models often send just a date.
    if value and len(value) == 10:
        return f"{value}T00:00:00Z"
    return value


# ---- definitions ----

_REPO_ARG = {"type": "string", "description": "owner/name, or just name for the default owner's repos"}

TOOLS = [
    Tool(
        name="list_branches",
        description=(
            "The repo's branches, the default one first, with each tip's short SHA. When a file, function or "
            "change isn't on the default branch, list the branches and look on the others with ref."
        ),
        args_schema={"type": "object", "properties": {"repo": _REPO_ARG}, "required": ["repo"], "additionalProperties": False},
        run=list_branches,
        mutating=False,
        provenance="observed",
    ),
    Tool(
        name="list_commits",
        description=(
            "Recent commits in a repo, newest first, one line each: short SHA, date (UTC), author, subject. "
            "No diffs: use get_commit for one commit, or compare for a range. Filter with since/until (YYYY-MM-DD), path or author."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "repo": _REPO_ARG,
                "ref": {"type": "string", "description": "Branch to list; default the default branch"},
                "since": {"type": "string", "description": "Only commits after this date, YYYY-MM-DD"},
                "until": {"type": "string", "description": "Only commits before this date, YYYY-MM-DD"},
                "path": {"type": "string", "description": "Only commits that touched this file or folder"},
                "author": {"type": "string", "description": "GitHub username or email"},
                "limit": {"type": "integer", "minimum": 1, "maximum": COMMITS_MAX},
            },
            "required": ["repo"],
            "additionalProperties": False,
        },
        run=list_commits,
        mutating=False,
        provenance="observed",
    ),
    Tool(
        name="get_commit",
        description=(
            "One commit in full: message, files changed with +/- counts, and patches for the biggest changes."
        ),
        args_schema={
            "type": "object",
            "properties": {"repo": _REPO_ARG, "sha": {"type": "string", "description": "Commit SHA (short is fine)"}},
            "required": ["repo", "sha"],
            "additionalProperties": False,
        },
        run=get_commit,
        mutating=False,
        provenance="observed",
    ),
    Tool(
        name="compare",
        description=(
            "Everything between two points in one call: the commits and the combined file changes and patches. "
            "base and head are branches, tags or SHAs, e.g. main and agent-loop. For 'what changed since a date', "
            "list_commits first, then compare its oldest_parent with the newest SHA."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "repo": _REPO_ARG,
                "base": {"type": "string", "description": "The older point"},
                "head": {"type": "string", "description": "The newer point"},
            },
            "required": ["repo", "base", "head"],
            "additionalProperties": False,
        },
        run=compare,
        mutating=False,
        provenance="observed",
    ),
]

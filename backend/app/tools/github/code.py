"""Tools for finding and reading code: list_repos, get_repo, get_tree, get_file,
search_code. See docs/specs/agents/"GitHub Agent.md" §4.1.

Each tool fetches, then hands GitHub's JSON to a plain `shape_*` function that
keeps what answers questions and says what it cut. The shaping is what the
tests cover (tests/test_github_tools.py).
"""

import asyncio
import json
import time
from typing import Any

from app.config import get_settings
from app.connectors import get_credential
from app.tools.base import Tool
from app.tools.github.client import RAW, GitHubError, full_name, get, graphql, url_part

# Caps, so one result stays around 6,000-8,000 characters (spec §5, Context).
README_LINES = 60
TREE_MAX_PATHS = 300
FILE_MAX_LINES = 250
FILE_MAX_CHARS = 8000
LINE_MAX_CHARS = 300
SEARCH_MAX_MATCHES = 30

# search_code reads files through GraphQL, this many per request.
SEARCH_BATCH = 50
# Files larger than this, or past this many, aren't searched.
SEARCH_FILE_MAX_BYTES = 300_000
SEARCH_MAX_FILES = 1500
# A repo's files stay cached this long, by tree SHA, so a second search is free.
SEARCH_CACHE_S = 300

BINARY_EXTENSIONS = frozenset(
    "png jpg jpeg gif webp ico bmp tiff avif heic svgz psd "
    "mp4 mov webm mkv avi mp3 wav flac ogg m4a "
    "zip gz tgz bz2 xz 7z rar tar jar whl "
    "woff woff2 ttf otf eot "
    "pdf doc docx xls xlsx ppt pptx "
    "pyc so dylib dll exe bin o a class "
    "gguf safetensors pt pth onnx npy npz pkl parquet sqlite db".split()
)


def is_binary_path(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    return "." in name and name.rsplit(".", 1)[-1] in BINARY_EXTENSIONS


# ---- list_repos ----


async def list_repos(owner: str | None = None, limit: int = 15) -> dict[str, Any]:
    limit = max(1, min(int(limit), 50))
    params = {"sort": "pushed", "per_page": limit}
    default = get_settings().github_default_owner
    if (owner is None or owner.lower() == default.lower()) and await get_credential("github"):
        # The token's own repos, private ones included. /users/{owner}/repos
        # lists only public ones, even for the token's own owner: asked that
        # way, the agent concluded the private virgil repo didn't exist.
        data = await get("/user/repos", params={**params, "affiliation": "owner"}, what="Your repos")
    else:
        owner = owner or default
        data = await get(f"/users/{url_part(owner)}/repos", params=params, what=f"User {owner}")
    return shape_repos(data)


def shape_repos(data: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "repos": [
            {
                "repo": r["full_name"],
                "description": r.get("description"),
                "language": r.get("language"),
                "pushed": _day(r.get("pushed_at")),
                "private": r.get("private", False),
            }
            for r in data
        ]
    }


# ---- get_repo ----


async def get_repo(repo: str) -> dict[str, Any]:
    name = full_name(repo)
    meta, readme = await asyncio.gather(
        get(f"/repos/{name}", what=name),
        get(f"/repos/{name}/readme", accept=RAW, what=f"{name}'s README"),
        return_exceptions=True,
    )
    if isinstance(meta, BaseException):
        raise meta
    # A repo without a README is still a repo.
    return shape_repo(meta, None if isinstance(readme, BaseException) else readme)


def shape_repo(meta: dict[str, Any], readme: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "repo": meta["full_name"],
        "description": meta.get("description"),
        "default_branch": meta.get("default_branch"),
        "language": meta.get("language"),
        "pushed": _day(meta.get("pushed_at")),
        "private": meta.get("private", False),
        "open_issues": meta.get("open_issues_count"),
    }
    if readme is None:
        out["readme"] = None
    else:
        lines = readme.splitlines()
        out["readme"] = "\n".join(line[:LINE_MAX_CHARS] for line in lines[:README_LINES])
        if len(lines) > README_LINES:
            out["readme_more"] = f"{len(lines) - README_LINES} more lines: get_file(path='README.md')"
    return out


# ---- get_tree ----


async def get_tree(repo: str, path: str = "", ref: str = "HEAD") -> dict[str, Any]:
    name = full_name(repo)
    data = await get(f"/repos/{name}/git/trees/{url_part(ref, slashes=True)}", params={"recursive": "1"}, what=f"{name} at {ref}")
    return shape_tree(data, name, path, ref)


def shape_tree(data: dict[str, Any], repo: str, path: str, ref: str) -> dict[str, Any]:
    prefix = path.strip("/")
    under = [
        e["path"]
        for e in data.get("tree", [])
        if e.get("type") == "blob" and (not prefix or e["path"] == prefix or e["path"].startswith(prefix + "/"))
    ]
    text = [p for p in under if not is_binary_path(p)]
    shown = text[:TREE_MAX_PATHS]
    out: dict[str, Any] = {"repo": repo, "ref": ref, "path": prefix or "/", "files": "\n".join(shown)}
    if not under:
        out["note"] = f"No files under '{prefix}'. Check the path with get_tree on its parent folder."
    if binary := len(under) - len(text):
        out["binary_skipped"] = binary
        if not text:
            out["note"] = f"Only binary files here ({binary}: images, video, fonts and the like), which can't be read as text"
    if len(text) > TREE_MAX_PATHS:
        out["more"] = f"{len(text) - TREE_MAX_PATHS} more files not shown: ask for a subfolder with path"
    if data.get("truncated"):
        out["github_truncated"] = "GitHub cut this tree short: list subfolders with path"
    return out


# ---- get_file ----


async def get_file(
    repo: str, path: str, ref: str | None = None, start_line: int = 1, end_line: int | None = None
) -> dict[str, Any]:
    name = full_name(repo)
    path = path.strip("/")
    if is_binary_path(path):
        raise GitHubError(f"{path} is a binary file and can't be read as text")
    text = await get(
        f"/repos/{name}/contents/{url_part(path, slashes=True)}",
        params={"ref": ref} if ref else None,
        accept=RAW,
        what=f"{path} in {name}" + (f" at {ref}" if ref else ""),
    )
    if _is_directory_listing(text):
        raise GitHubError(f"{path} is a folder: use get_tree(path='{path}')")
    if "\x00" in text[:8000]:
        raise GitHubError(f"{path} is a binary file and can't be read as text")
    return {"repo": name, "path": path, "ref": ref or "default branch", **slice_lines(text, start_line, end_line)}


def slice_lines(text: str, start_line: int = 1, end_line: int | None = None) -> dict[str, Any]:
    """Numbered lines from start_line to end_line, at most FILE_MAX_LINES and
    FILE_MAX_CHARS, with a note on how to read on if more was asked for or exists."""
    lines = text.splitlines()
    total = len(lines)
    start = max(1, int(start_line))
    end = total if end_line is None else min(total, int(end_line))
    if start > total:
        return {"total_lines": total, "lines": "", "note": f"The file has {total} lines; start_line {start} is past the end"}
    width = len(str(end))
    out_lines: list[str] = []
    chars = 0
    last = start - 1
    for n in range(start, end + 1):
        line = lines[n - 1]
        if len(line) > LINE_MAX_CHARS:
            line = line[:LINE_MAX_CHARS] + " …"
        numbered = f"{n:>{width}}  {line}"
        if len(out_lines) >= FILE_MAX_LINES or chars + len(numbered) > FILE_MAX_CHARS:
            break
        out_lines.append(numbered)
        chars += len(numbered) + 1
        last = n
    out: dict[str, Any] = {"start_line": start, "end_line": last, "total_lines": total, "lines": "\n".join(out_lines)}
    if last < end:
        out["more"] = f"Lines {last + 1}-{end} not shown: ask again with start_line={last + 1}"
    elif end_line is None and last < total:
        out["more"] = f"Lines {last + 1}-{total} not shown: ask again with start_line={last + 1}"
    return out


def _is_directory_listing(text: str) -> bool:
    # The raw media type on a folder still returns the JSON listing.
    if not text.startswith("["):
        return False
    try:
        data = json.loads(text)
    except ValueError:
        return False
    return isinstance(data, list) and all(isinstance(e, dict) and "type" in e for e in data)


# ---- search_code ----
#
# GitHub's code search API doesn't index every repo (Nov 8, 2026: it found nothing
# in matthew-beep/agents) and only covers the default branch. So this reads the
# repo's text files itself: the tree (1 request), then their contents through
# GraphQL, SEARCH_BATCH files a request, and searches them in memory.

_cache: dict[str, tuple[float, dict[str, str], str | None]] = {}


async def search_code(query: str, repo: str, path: str = "", ref: str = "HEAD") -> dict[str, Any]:
    name = full_name(repo)
    if not query.strip():
        raise GitHubError("query is empty")
    texts, note = await _repo_texts(name, ref)
    return search_texts(texts, query, path, name, ref, note)


def search_texts(
    texts: dict[str, str], query: str, path: str, repo: str, ref: str, note: str | None = None
) -> dict[str, Any]:
    """Lines containing `query`, case-insensitively, under `path`."""
    needle = query.lower()
    prefix = path.strip("/")
    matches: list[str] = []
    total = 0
    files: set[str] = set()
    for file_path in sorted(texts):
        if prefix and not (file_path == prefix or file_path.startswith(prefix + "/")):
            continue
        for n, line in enumerate(texts[file_path].splitlines(), 1):
            if needle in line.lower():
                total += 1
                files.add(file_path)
                if len(matches) < SEARCH_MAX_MATCHES:
                    matches.append(f"{file_path}:{n}: {line.strip()[:200]}")
    out: dict[str, Any] = {
        "repo": repo,
        "ref": ref,
        "query": query,
        "matches": "\n".join(matches),
        "total_matches": total,
        "files_matched": len(files),
    }
    if total > len(matches):
        out["more"] = f"{total - len(matches)} more matches not shown: narrow the query or pass path"
    if not total:
        out["note"] = "No matches. The search is plain text, not a regex; try a shorter or different term"
    if note:
        out["searched"] = note
    return out


async def _repo_texts(name: str, ref: str) -> tuple[dict[str, str], str | None]:
    """Every text file in the repo at `ref`, cached by tree SHA. The second value
    says what was left out, if anything."""
    tree = await get(f"/repos/{name}/git/trees/{url_part(ref, slashes=True)}", params={"recursive": "1"}, what=f"{name} at {ref}")
    key = f"{name}@{tree['sha']}"
    if (hit := _cache.get(key)) and time.monotonic() - hit[0] < SEARCH_CACHE_S:
        return hit[1], hit[2]

    blobs = [e for e in tree.get("tree", []) if e.get("type") == "blob" and not is_binary_path(e["path"])]
    small = [e["path"] for e in blobs if e.get("size", 0) <= SEARCH_FILE_MAX_BYTES]
    paths = small[:SEARCH_MAX_FILES]
    skipped = len(blobs) - len(paths)

    owner, repo = name.split("/", 1)
    texts: dict[str, str] = {}
    batches = [paths[i : i + SEARCH_BATCH] for i in range(0, len(paths), SEARCH_BATCH)]
    results = await asyncio.gather(*(_fetch_texts(owner, repo, ref, batch) for batch in batches))
    for result in results:
        texts.update(result)

    note = f"{len(texts)} text files; {skipped} skipped as too large or past the limit" if skipped else None
    _cache[key] = (time.monotonic(), texts, note)
    # A small cache: drop anything stale when adding.
    for k in [k for k, v in _cache.items() if time.monotonic() - v[0] >= SEARCH_CACHE_S]:
        del _cache[k]
    return texts, note


async def _fetch_texts(owner: str, repo: str, ref: str, paths: list[str]) -> dict[str, str]:
    decl = ", ".join(f"$e{i}: String!" for i in range(len(paths)))
    fields = " ".join(f"f{i}: object(expression: $e{i}) {{ ... on Blob {{ text isBinary }} }}" for i in range(len(paths)))
    query = f"query($owner: String!, $name: String!, {decl}) {{ repository(owner: $owner, name: $name) {{ {fields} }} }}"
    variables = {"owner": owner, "name": repo, **{f"e{i}": f"{ref}:{p}" for i, p in enumerate(paths)}}
    data = await graphql(query, variables, what=f"{owner}/{repo}")
    found = data.get("repository") or {}
    out: dict[str, str] = {}
    for i, p in enumerate(paths):
        blob = found.get(f"f{i}")
        if blob and not blob.get("isBinary") and blob.get("text") is not None:
            out[p] = blob["text"]
    return out


def _day(iso: str | None) -> str | None:
    # "2026-11-08T23:30:53Z" → "2026-11-08": the day is what questions need.
    return iso[:10] if iso else None


# ---- definitions ----

_REPO_ARG = {"type": "string", "description": "owner/name, or just name for the default owner's repos"}

TOOLS = [
    Tool(
        name="list_repos",
        description=(
            "List which repos exist, most recently pushed first. Without owner: your own, private ones included. "
            "Only for questions about which repos there are: when the question names a repo, skip this and use "
            "the tool for the question."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "owner": {"type": "string", "description": "A GitHub user; leave out for your own repos"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "additionalProperties": False,
        },
        run=list_repos,
        mutating=False,
        provenance="observed",
    ),
    Tool(
        name="get_repo",
        description=(
            "What a repo is for: description, default branch, language, last push, and the start of its README. "
            "Not for finding things inside it: use search_code or get_tree."
        ),
        args_schema={"type": "object", "properties": {"repo": _REPO_ARG}, "required": ["repo"], "additionalProperties": False},
        run=get_repo,
        mutating=False,
        provenance="observed",
    ),
    Tool(
        name="get_tree",
        description=(
            "List the files in a repo, or under one folder with path, one path per line. "
            "Binary files are left out. Use it for how a repo or folder is laid out, and to find files by name."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "repo": _REPO_ARG,
                "path": {"type": "string", "description": "A folder, e.g. backend/app; leave out for the whole repo"},
                "ref": {"type": "string", "description": "Branch, tag or commit; default the default branch"},
            },
            "required": ["repo"],
            "additionalProperties": False,
        },
        run=get_tree,
        mutating=False,
        provenance="observed",
    ),
    Tool(
        name="get_file",
        description=(
            f"Read a file's lines, numbered, at most {FILE_MAX_LINES} per call. "
            "For a long file, read the part you need with start_line and end_line."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "repo": _REPO_ARG,
                "path": {"type": "string", "description": "The file's path in the repo, e.g. backend/app/turns.py"},
                "ref": {"type": "string", "description": "Branch, tag or commit; default the default branch"},
                "start_line": {"type": "integer", "minimum": 1},
                "end_line": {"type": "integer", "minimum": 1},
            },
            "required": ["repo", "path"],
            "additionalProperties": False,
        },
        run=get_file,
        mutating=False,
        provenance="observed",
    ),
    Tool(
        name="search_code",
        description=(
            "Find lines containing some text in one repo, case-insensitive, plain text (not a regex). "
            "Returns path:line: text for each match. The first step for 'where is X', 'how does X work' and "
            "'is there anything about X': search for a distinctive word or name, e.g. 'def decide' or 'rate limit'. "
            "Works on any branch with ref."
        ),
        args_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The text to find"},
                "repo": _REPO_ARG,
                "path": {"type": "string", "description": "Only search under this folder"},
                "ref": {"type": "string", "description": "Branch, tag or commit; default the default branch"},
            },
            "required": ["query", "repo"],
            "additionalProperties": False,
        },
        run=search_code,
        mutating=False,
        provenance="observed",
    ),
]

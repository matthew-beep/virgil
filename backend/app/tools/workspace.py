"""The Playground's in-memory workspace, and the two checks every change goes
through (docs/specs/agents/Coding Agent.md).

Files live only in memory as `dict[str, str]` (relative path -> source); the
browser keeps them between requests. Nothing is written to disk:
- `check_build` pipes the files to frontend/scripts/check-playground-build.mjs
  (esbuild over a virtual file system) and gets back exact file:line:col errors
  or the bundle the preview will load.
- `run_check` pipes that bundle to frontend/scripts/run-playground.mjs, which
  loads it in headless Chromium the way the preview iframe does and reports
  runtime errors and whether anything rendered.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from app.config import REPO_ROOT

MAX_FILES = 12
MAX_FILE_BYTES = 60_000
MAX_TOTAL_BYTES = 200_000

FRONTEND = REPO_ROOT / "frontend"
BUILD_SCRIPT = FRONTEND / "scripts" / "check-playground-build.mjs"
RUN_SCRIPT = FRONTEND / "scripts" / "run-playground.mjs"

BUILD_TIMEOUT_S = 15.0
RUN_TIMEOUT_S = 25.0


def normalize_path(raw: str) -> str:
    """Validate and normalize a relative virtual file path."""
    cleaned = re.sub(r"^(?:\./)+", "", raw.strip().replace("\\", "/"))
    if not cleaned or cleaned.startswith("/"):
        raise ValueError(f"Invalid path '{raw}': use a relative path like 'App.tsx' or 'components/Chart.tsx'.")
    parts = PurePosixPath(cleaned).parts
    if any(p in ("..", "", ".") for p in parts):
        raise ValueError(f"Invalid path '{raw}': '..' is not allowed.")
    return "/".join(parts)


@dataclass
class VirtualWorkspace:
    """The files for one request, and what they were when it started."""

    files: dict[str, str] = field(default_factory=dict)
    original: dict[str, str] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self.files = {normalize_path(k): v for k, v in self.files.items()}
        self.original = dict(self.files)

    def write(self, path: str, content: str) -> str | None:
        """Create or replace a file. Returns an error message, or None."""
        norm = normalize_path(path)
        encoded = len(content.encode("utf-8"))
        if encoded > MAX_FILE_BYTES:
            return f"{norm} is {encoded} bytes (max {MAX_FILE_BYTES}). Split it into smaller files."
        if norm not in self.files and len(self.files) >= MAX_FILES:
            return f"The workspace already has {MAX_FILES} files (the most it can hold)."
        others = sum(len(v.encode("utf-8")) for k, v in self.files.items() if k != norm)
        if others + encoded > MAX_TOTAL_BYTES:
            return f"The workspace would exceed {MAX_TOTAL_BYTES} bytes."
        self.files[norm] = content
        return None

    def summary_tree(self) -> str:
        if not self.files:
            return "(empty workspace)"
        return "\n".join(f"- {p} ({_line_count(self.files[p])} lines)" for p in sorted(self.files))

    def edited_lines(self) -> dict[str, list[int]]:
        """Per file changed since the request started: the 1-based lines in its
        current content that are new or changed (for the UI's diff markers)."""
        out: dict[str, list[int]] = {}
        for path, content in self.files.items():
            before = self.original.get(path)
            if before == content:
                continue
            new_lines = content.split("\n")
            if before is None:
                out[path] = list(range(1, len(new_lines) + 1))
                continue
            changed: list[int] = []
            matcher = difflib.SequenceMatcher(a=before.split("\n"), b=new_lines, autojunk=False)
            for tag, _, _, j1, j2 in matcher.get_opcodes():
                if tag in ("replace", "insert"):
                    changed.extend(range(j1 + 1, j2 + 1))
            if changed:
                out[path] = changed
        return out

    async def check_build(self) -> dict[str, Any]:
        """{ok: true, kind, entry, bundle?} or {ok: false, errors: [{file, line, col, message}]}."""
        if not self.files:
            return _fail("The workspace has no files.", infra=False)
        return await _run_node(BUILD_SCRIPT, {"files": self.files}, BUILD_TIMEOUT_S, "Build check")


async def run_check(kind: str, *, bundle: str | None = None, html: str | None = None) -> dict[str, Any]:
    """{ok, mounted, errors: [str], warnings: [str], ms}. React needs `bundle`,
    HTML needs `html`."""
    payload: dict[str, Any] = {"kind": kind}
    if kind == "react":
        payload["bundle"] = bundle or ""
    else:
        payload["html"] = html or ""
    result = await _run_node(RUN_SCRIPT, payload, RUN_TIMEOUT_S, "Run check")
    if "errors" in result and result["errors"] and isinstance(result["errors"][0], dict):
        # _run_node's own failure shape: flatten to the run check's.
        result["errors"] = [e.get("message", "") for e in result["errors"]]
    return result


async def _run_node(script: Path, payload: dict[str, Any], timeout: float, what: str) -> dict[str, Any]:
    node = shutil.which("node")
    if not node:
        return _fail(f"{what} unavailable: Node.js isn't installed or on PATH.")
    if not script.exists():
        return _fail(f"{what} unavailable: {script.name} is missing.")
    proc = await asyncio.create_subprocess_exec(
        node,
        str(script),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(FRONTEND),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(json.dumps(payload).encode("utf-8")), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return _fail(f"{what} timed out after {int(timeout)}s.")
    if not stdout:
        return _fail(stderr.decode("utf-8", errors="replace").strip()[:500] or f"{what} produced no output.")
    try:
        return json.loads(stdout.decode("utf-8"))
    except json.JSONDecodeError:
        return _fail(stdout.decode("utf-8", errors="replace")[:500])


def _fail(message: str, *, infra: bool = True) -> dict[str, Any]:
    """A failure of the check itself (not of the code): `infra` tells the
    pipeline not to ask the model to fix it."""
    return {"ok": False, "infra": infra, "errors": [{"file": "", "line": 0, "col": 0, "message": message}]}


def _line_count(content: str) -> int:
    return content.count("\n") + (1 if content else 0)

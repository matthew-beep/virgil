"""Virtual multi-file workspace tools for coding_agent (docs/specs/agents/Coding Agent.md).

Files live purely in memory as a `dict[str, str]` (relative path -> UTF-8 source).
Nothing is written to disk: `check_build` pipes the dict to a tiny esbuild
virtual-FS checker over stdin and returns exact file:line:col errors.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from app.config import REPO_ROOT

MAX_FILES = 12
MAX_FILE_BYTES = 60_000
MAX_TOTAL_BYTES = 200_000
MAX_READ_LINES = 200

CHECK_SCRIPT = REPO_ROOT / "frontend" / "scripts" / "check-playground-build.mjs"


def normalize_path(raw: str) -> str:
    """Validate and normalize a relative virtual file path."""
    cleaned = raw.strip().replace("\\", "/").lstrip("./")
    if not cleaned or cleaned.startswith("/"):
        raise ValueError(f"Invalid path '{raw}': use a relative path like 'App.tsx' or 'components/Chart.tsx'.")
    parts = PurePosixPath(cleaned).parts
    if any(p in ("..", "", ".") for p in parts):
        raise ValueError(f"Invalid path '{raw}': '..' is not allowed.")
    return "/".join(parts)


@dataclass
class VirtualWorkspace:
    """In-memory file map mutated by coding_agent tools during a single turn."""

    files: dict[str, str] = field(default_factory=dict)
    # Per-file added line numbers (1-indexed) from the latest turn, for UI diff markers.
    edited_lines: dict[str, list[int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        normalized: dict[str, str] = {}
        for k, v in self.files.items():
            normalized[normalize_path(k)] = v
        self.files = normalized

    def total_bytes(self) -> int:
        return sum(len(v.encode("utf-8")) for v in self.files.values())

    def summary_tree(self) -> str:
        """Compact file list for the system/turn header (~50 tokens)."""
        if not self.files:
            return "(empty workspace)"
        lines = []
        for path in sorted(self.files):
            content = self.files[path]
            n_lines = content.count("\n") + (1 if content else 0)
            lines.append(f"- {path} ({n_lines} lines, {len(content.encode('utf-8'))} bytes)")
        return "\n".join(lines)

    def list_files(self) -> dict[str, Any]:
        return {
            "files": [
                {
                    "path": path,
                    "lines": self.files[path].count("\n") + (1 if self.files[path] else 0),
                    "bytes": len(self.files[path].encode("utf-8")),
                }
                for path in sorted(self.files)
            ]
        }

    def read_file(self, path: str, start_line: int | None = None, end_line: int | None = None) -> dict[str, Any]:
        norm = normalize_path(path)
        if norm not in self.files:
            return {"error": f"File '{norm}' does not exist. Existing files: {', '.join(sorted(self.files)) or 'none'}."}
        all_lines = self.files[norm].splitlines()
        total = len(all_lines)
        start = max(1, start_line or 1)
        end = min(total, end_line or (start + MAX_READ_LINES - 1))
        if end - start + 1 > MAX_READ_LINES:
            end = start + MAX_READ_LINES - 1
        snippet = "\n".join(f"{i}: {all_lines[i - 1]}" for i in range(start, end + 1))
        return {
            "path": norm,
            "start_line": start,
            "end_line": end,
            "total_lines": total,
            "content": snippet,
            "truncated": end < total,
        }

    def write_file(self, path: str, content: str) -> dict[str, Any]:
        norm = normalize_path(path)
        encoded = len(content.encode("utf-8"))
        if encoded > MAX_FILE_BYTES:
            return {"error": f"'{norm}' is {encoded} bytes (max {MAX_FILE_BYTES}). Split it into smaller files."}
        if norm not in self.files and len(self.files) >= MAX_FILES:
            return {"error": f"Workspace already has {MAX_FILES} files (max {MAX_FILES})."}
        other_bytes = sum(len(v.encode("utf-8")) for k, v in self.files.items() if k != norm)
        if other_bytes + encoded > MAX_TOTAL_BYTES:
            return {"error": f"Workspace would exceed {MAX_TOTAL_BYTES} bytes total."}
        existed = norm in self.files
        self.files[norm] = content
        n_lines = content.count("\n") + (1 if content else 0)
        return {"ok": True, "path": norm, "lines": n_lines, "created": not existed}

    def edit_file(self, path: str, old_str: str, new_str: str) -> dict[str, Any]:
        norm = normalize_path(path)
        if norm not in self.files:
            return {"error": f"File '{norm}' does not exist. Use write_file to create it."}
        if not old_str:
            return {"error": "old_str must be non-empty."}
        current = self.files[norm]
        count = current.count(old_str)
        if count == 0:
            return {
                "error": (
                    f"old_str was not found in '{norm}'. Call read_file on '{norm}' to see the exact lines "
                    "and retry with an exact match."
                )
            }
        if count > 1:
            return {
                "error": (
                    f"old_str matched {count} places in '{norm}'. Include 1-2 surrounding lines so it matches once."
                )
            }
        idx = current.index(old_str)
        start_line = current[:idx].count("\n") + 1
        updated = current[:idx] + new_str + current[idx + len(old_str) :]
        if len(updated.encode("utf-8")) > MAX_FILE_BYTES:
            return {"error": f"Edit would make '{norm}' exceed {MAX_FILE_BYTES} bytes."}
        self.files[norm] = updated

        old_lines = old_str.splitlines()
        new_lines = new_str.splitlines()
        added = max(0, len(new_lines) - len(old_lines)) or (len(new_lines) if new_str != old_str else 0)
        removed = max(0, len(old_lines) - len(new_lines)) or (len(old_lines) if new_str != old_str else 0)
        if new_lines:
            touched = list(range(start_line, start_line + len(new_lines)))
            existing = set(self.edited_lines.get(norm, []))
            existing.update(touched)
            self.edited_lines[norm] = sorted(existing)
        return {
            "ok": True,
            "path": norm,
            "start_line": start_line,
            "lines_added": added,
            "lines_removed": removed,
            "total_lines": updated.count("\n") + (1 if updated else 0),
        }

    def delete_file(self, path: str) -> dict[str, Any]:
        norm = normalize_path(path)
        if norm not in self.files:
            return {"error": f"File '{norm}' does not exist."}
        del self.files[norm]
        self.edited_lines.pop(norm, None)
        return {"ok": True, "path": norm}

    async def check_build(self) -> dict[str, Any]:
        """Validate syntax, relative imports, and allowed packages via esbuild."""
        if not self.files:
            return {"ok": False, "errors": [{"file": "", "line": 0, "col": 0, "message": "Workspace has no files."}]}
        node = shutil.which("node")
        if not node or not CHECK_SCRIPT.exists():
            return {"ok": True, "files": sorted(self.files), "warning": "node/esbuild checker unavailable"}

        payload = json.dumps({"files": self.files}).encode("utf-8")
        proc = await asyncio.create_subprocess_exec(
            node,
            str(CHECK_SCRIPT),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(REPO_ROOT / "frontend"),
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(payload), timeout=15.0)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return {"ok": False, "errors": [{"file": "", "line": 0, "col": 0, "message": "Build check timed out."}]}

        if not stdout:
            msg = stderr.decode("utf-8", errors="replace").strip() or "Build checker produced no output."
            return {"ok": False, "errors": [{"file": "", "line": 0, "col": 0, "message": msg}]}
        try:
            return json.loads(stdout.decode("utf-8"))
        except json.JSONDecodeError:
            return {
                "ok": False,
                "errors": [{"file": "", "line": 0, "col": 0, "message": stdout.decode("utf-8", errors="replace")[:500]}],
            }


# OpenAI-format tool definitions passed to llm.complete_with_tools.
WORKSPACE_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List all files currently in the virtual workspace with line and byte counts.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read numbered lines from a file in the virtual workspace (up to 200 lines per call).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path, e.g. 'App.tsx' or 'data.ts'."},
                    "start_line": {"type": "integer", "description": "1-based start line (optional)."},
                    "end_line": {"type": "integer", "description": "1-based end line inclusive (optional)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or completely replace a file in the virtual workspace. Split larger UIs into 2-4 focused files (e.g. data.ts, components, App.tsx).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path, e.g. 'App.tsx', 'data.ts', 'Chart.tsx'."},
                    "content": {"type": "string", "description": "Complete file contents."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Surgically replace an exact substring in an existing file. Preferred for bug fixes and follow-up edits instead of rewriting the whole file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path of an existing file."},
                    "old_str": {"type": "string", "description": "Exact existing text to replace (must match uniquely)."},
                    "new_str": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_str", "new_str"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Delete an unused file from the virtual workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Relative path to delete."}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_build",
            "description": "Compile and validate all virtual workspace files (syntax, relative imports, allowed packages, default export). Always call this before finishing.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]

"""Virtual multi-file coding_agent loop for Playground v2.5 (docs/specs/agents/Coding Agent.md).

Instead of one-shot full-file generation and full-file Fix rewrites, the model
operates on an in-memory `VirtualWorkspace` (`dict[str, str]`) using
list_files, read_file, write_file, edit_file, delete_file, and check_build.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from app import llm
from app.tools.workspace import WORKSPACE_TOOLS, VirtualWorkspace

# Kept in sync with frontend/app/playground/previewFrame.ts.
PLAYGROUND_LIBRARIES = "react, lucide-react (icons), recharts (charts)"

# Per-step token cap: enough for a focused ~300-line module without runaway 30k outputs.
STEP_MAX_TOKENS = 6144
STEP_TEMPERATURE = 0.2
MAX_STEPS_INITIAL = 10
MAX_STEPS_FOLLOWUP = 6
MAX_AUTO_REPAIRS = 2

SYSTEM_PROMPT = f"""You are Virgil's coding_agent working inside a virtual multi-file frontend workspace.
Use your tools to build or edit a clean, working UI preview, then stop with a brief 1-sentence summary.

Runtime rules (strictly enforced by check_build and the offline CSP iframe):
- React apps: entry file MUST be `App.tsx` with `export default function App()`.
- Allowed external packages ONLY: {PLAYGROUND_LIBRARIES}. Do NOT import any other npm package.
- Style with Tailwind CSS classes (no CSS files, no CSS imports).
- Relative imports between your own files ARE supported (e.g. `import {{ data }} from "./data"` or `import {{ Chart }} from "./Chart"`).
- No network requests (`fetch`, APIs, external images, CDN scripts/fonts). Use inline SVG, emoji, CSS, and realistic sample data.
- Keep state in React (`useState` / `useReducer`): `localStorage` and `sessionStorage` do not work in the sandbox.
- Plain HTML (`index.html`), SVG (`graphic.svg`), or Markdown (`doc.md`) are also supported when React isn't needed.

Workflow rules:
- For anything beyond a tiny widget, split into 2-4 focused files (e.g. `data.ts`, `Chart.tsx`, `App.tsx`) so each file stays concise (~100-300 lines) and never gets truncated.
- When editing an existing workspace or fixing an error: call `read_file` on the relevant lines and use `edit_file` (surgical search/replace) instead of rewriting the whole file with `write_file`.
- Always call `check_build` after writing/editing files, and fix any errors it reports before finishing.
- No placeholders, no TODOs, no `...`."""


def _compact_history(messages: list[dict[str, Any]], keep_recent: int = 4) -> None:
    """Replace old verbose write_file / read_file payloads with 1-line receipts
    so multi-step loops stay well inside 16k-64k local context windows."""
    if len(messages) <= 2 + keep_recent:
        return
    cutoff = len(messages) - keep_recent
    for i in range(2, cutoff):
        msg = messages[i]
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            for tc in msg["tool_calls"]:
                fn = tc.get("function") or {}
                if fn.get("name") == "write_file":
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                        path = args.get("path", "?")
                        content = args.get("content", "")
                        if len(content) > 240:
                            n_lines = content.count("\n") + 1
                            fn["arguments"] = json.dumps({"path": path, "content": f"<written: {n_lines} lines>"})
                    except (ValueError, TypeError):
                        pass
        elif msg.get("role") == "tool":
            raw = msg.get("content") or ""
            if len(raw) > 500:
                try:
                    data = json.loads(raw)
                    if "content" in data and "path" in data:
                        msg["content"] = json.dumps(
                            {
                                "path": data["path"],
                                "start_line": data.get("start_line"),
                                "end_line": data.get("end_line"),
                                "note": "omitted from earlier step; call read_file again if needed",
                            }
                        )
                except (ValueError, TypeError):
                    pass


def _format_errors(errors: list[dict[str, Any]]) -> str:
    lines = []
    for err in errors[:6]:
        loc = f"{err.get('file', '')}:{err.get('line', 0)}:{err.get('col', 0)}" if err.get("file") else "build"
        lines.append(f"- {loc}: {err.get('message', '')}")
    return "\n".join(lines)


async def run_coding_agent(
    prompt: str,
    files: dict[str, str] | None = None,
    *,
    think: bool = False,
    fix_error: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run coding_agent on a virtual workspace and yield structured SSE events."""
    start = time.perf_counter()
    workspace = VirtualWorkspace(files=dict(files or {}))
    is_followup = bool(workspace.files)
    max_steps = MAX_STEPS_FOLLOWUP if is_followup else MAX_STEPS_INITIAL

    if fix_error:
        user_content = (
            f"Current workspace files:\n{workspace.summary_tree()}\n\n"
            f"The live preview crashed with this runtime error:\n{fix_error}\n\n"
            "Inspect the relevant file with read_file, fix the bug surgically with edit_file, "
            "and verify with check_build."
        )
    elif is_followup:
        user_content = (
            f"Current workspace files:\n{workspace.summary_tree()}\n\n"
            f"User follow-up request: {prompt}\n\n"
            "Read only the files you need, make surgical edits with edit_file (or add a new file if needed), "
            "and verify with check_build."
        )
    else:
        user_content = f"Build this UI in the virtual workspace:\n{prompt}"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    total_gen_tokens = 0
    step_count = 0
    auto_fixes = 0
    build_clean = False
    dirty_since_check = False
    last_bundle: str | None = None
    final_summary = ""

    for _ in range(max_steps):
        _compact_history(messages)
        call_start = time.perf_counter()
        turn = await llm.complete_with_tools(
            messages=messages,
            tools=WORKSPACE_TOOLS,
            max_tokens=STEP_MAX_TOKENS,
            temperature=STEP_TEMPERATURE,
            think=think,
        )
        call_ms = int((time.perf_counter() - call_start) * 1000)
        turn_tokens = int((turn.timings or {}).get("predicted_n", 0))
        total_gen_tokens += turn_tokens

        if turn.thinking:
            yield {"type": "thinking", "content": turn.thinking, "latency_ms": call_ms}

        messages.append(turn.message)

        if not turn.calls:
            final_summary = turn.text.strip()
            # If files were modified without a passing check_build, run it automatically.
            if workspace.files and (dirty_since_check or not build_clean):
                chk_start = time.perf_counter()
                chk = await workspace.check_build()
                chk_ms = int((time.perf_counter() - chk_start) * 1000)
                step_count += 1
                ok = bool(chk.get("ok"))
                errors = chk.get("errors") or []
                yield {
                    "type": "step",
                    "op": "check_build",
                    "target": f"{len(workspace.files)} files compiled" if ok else (errors[0].get("file") or "build"),
                    "ok": ok,
                    "meta": "ok" if ok else f"{len(errors)} error{'s' if len(errors) != 1 else ''}",
                    "errors": errors,
                    "latency_ms": chk_ms,
                }
                if ok:
                    build_clean = True
                    dirty_since_check = False
                    last_bundle = chk.get("bundle") or None
                    break
                if auto_fixes < MAX_AUTO_REPAIRS:
                    auto_fixes += 1
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "check_build failed with:\n"
                                f"{_format_errors(errors)}\n\n"
                                "Use read_file around the failing line and fix it with edit_file, then call check_build."
                            ),
                        }
                    )
                    continue
            break

        per_call_tokens = turn_tokens // max(1, len(turn.calls))
        for call in turn.calls:
            step_count += 1
            t0 = time.perf_counter()
            try:
                args = json.loads(call.arguments or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be a JSON object")
            except ValueError as exc:
                result: dict[str, Any] = {"error": f"Invalid JSON arguments: {exc}"}
                args = {}
            else:
                result = await _dispatch_tool(workspace, call.name, args)

            tool_ms = int((time.perf_counter() - t0) * 1000)
            ok = "error" not in result and (call.name != "check_build" or bool(result.get("ok")))
            step_event = _build_step_event(call.name, args, result, ok, per_call_tokens, tool_ms, len(workspace.files))
            yield step_event

            if call.name in ("write_file", "edit_file", "delete_file") and ok:
                dirty_since_check = True
                build_clean = False
                last_bundle = None
                yield {
                    "type": "file_sync",
                    "files": dict(workspace.files),
                    "edited_lines": dict(workspace.edited_lines),
                }
            elif call.name == "check_build":
                if ok:
                    build_clean = True
                    dirty_since_check = False
                    last_bundle = result.pop("bundle", None) or None
                else:
                    build_clean = False
                    last_bundle = None
                    auto_fixes += 1

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result),
                }
            )

    # Final safety check if we hit max_steps while dirty.
    if workspace.files and dirty_since_check and not build_clean:
        chk_start = time.perf_counter()
        chk = await workspace.check_build()
        chk_ms = int((time.perf_counter() - chk_start) * 1000)
        ok = bool(chk.get("ok"))
        errors = chk.get("errors") or []
        build_clean = ok
        if ok:
            last_bundle = chk.get("bundle") or None
        yield {
            "type": "step",
            "op": "check_build",
            "target": f"{len(workspace.files)} files compiled" if ok else (errors[0].get("file") or "build"),
            "ok": ok,
            "meta": "ok" if ok else f"{len(errors)} error{'s' if len(errors) != 1 else ''}",
            "errors": errors,
            "latency_ms": chk_ms,
        }

    if final_summary:
        yield {"type": "summary", "text": final_summary}

    yield {
        "type": "done",
        "total_ms": int((time.perf_counter() - start) * 1000),
        "steps": step_count,
        "gen_tokens": total_gen_tokens,
        "auto_fixes": auto_fixes,
        "build_ok": build_clean,
        "files": dict(workspace.files),
        "edited_lines": dict(workspace.edited_lines),
        "bundle": last_bundle,
    }


async def _dispatch_tool(workspace: VirtualWorkspace, name: str, args: dict[str, Any]) -> dict[str, Any]:
    try:
        if name == "list_files":
            return workspace.list_files()
        if name == "read_file":
            return workspace.read_file(
                str(args.get("path", "")),
                args.get("start_line"),
                args.get("end_line"),
            )
        if name == "write_file":
            return workspace.write_file(str(args.get("path", "")), str(args.get("content", "")))
        if name == "edit_file":
            return workspace.edit_file(
                str(args.get("path", "")),
                str(args.get("old_str", "")),
                str(args.get("new_str", "")),
            )
        if name == "delete_file":
            return workspace.delete_file(str(args.get("path", "")))
        if name == "check_build":
            return await workspace.check_build()
        return {"error": f"Unknown tool '{name}'."}
    except ValueError as exc:
        return {"error": str(exc)}


def _build_step_event(
    op: str,
    args: dict[str, Any],
    result: dict[str, Any],
    ok: bool,
    tokens: int,
    latency_ms: int,
    file_count: int,
) -> dict[str, Any]:
    path = str(result.get("path") or args.get("path") or "")
    event: dict[str, Any] = {
        "type": "step",
        "op": op,
        "target": path or op,
        "ok": ok,
        "tokens": tokens,
        "latency_ms": latency_ms,
    }
    if not ok and "error" in result:
        event["meta"] = "failed"
        event["error"] = result["error"]
        return event

    if op == "write_file":
        event["meta"] = f"{result.get('lines', 0)} lines"
    elif op == "edit_file":
        added = result.get("lines_added", 0)
        removed = result.get("lines_removed", 0)
        event["lines_added"] = added
        event["lines_removed"] = removed
        event["meta"] = f"+{added} / -{removed}" + (f" · {tokens} tok" if tokens else "")
    elif op == "read_file":
        s = result.get("start_line", 1)
        e = result.get("end_line", 1)
        event["meta"] = f"L{s}–{e}"
    elif op == "delete_file":
        event["meta"] = "deleted"
    elif op == "list_files":
        event["target"] = f"{len(result.get('files', []))} files"
        event["meta"] = "listed"
    elif op == "check_build":
        errors = result.get("errors") or []
        if ok:
            event["target"] = f"{file_count} file{'s' if file_count != 1 else ''} compiled"
            event["meta"] = "ok"
        else:
            first = errors[0] if errors else {}
            loc = f"{first.get('file', 'build')}:{first.get('line', 0)}" if first.get("file") else "build"
            event["target"] = loc
            event["meta"] = f"{len(errors)} error{'s' if len(errors) != 1 else ''}"
            event["errors"] = errors
    return event

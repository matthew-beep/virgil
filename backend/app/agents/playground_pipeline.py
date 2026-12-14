"""The Playground's generate -> build -> run -> repair pipeline
(docs/specs/agents/Coding Agent.md).

The model only writes code, as plain text (app/agents/file_blocks.py). The
server drives every step: it applies the files, builds them with esbuild, runs
the bundle in headless Chromium, and on any failure sends the model the error
and the files that matter, for up to MAX_REPAIRS rounds. A preview is only
handed back once it has built and run.

Yields SSE-ready dicts:
- `thinking` {content}            thinking text, as it streams
- `code_delta` {text}             the model's reply, as it streams
- `step` {op, target, ok, meta, ...}  one finished step:
      generate | continue | write | edit | build | run | repair
- `file_sync` {files, edited_lines}   after files change
- `summary` {text}
- `done` {...}                    always last
"""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator
from typing import Any

from app import llm
from app.agents.file_blocks import Parsed, apply_edit, join_continuation, parse_reply
from app.tools.workspace import VirtualWorkspace, run_check

# Kept in sync with LIBRARIES in frontend/lib/playground/document.mjs.
PLAYGROUND_LIBRARIES = "react, lucide-react (icons), recharts (charts)"

GEN_MAX_TOKENS = 8192
TEMPERATURE = 0.2
MAX_CONTINUATIONS = 2
MAX_REPAIRS = 3
# For fitting files into the repair prompt when the context size is known.
CHARS_PER_TOKEN = 3.5
DEFAULT_CONTEXT = 32_768
PROMPT_OVERHEAD_TOKENS = 2_000

SYSTEM_PROMPT = f"""You are Virgil's Playground coder. You write small, self-contained frontend apps that run in an offline, sandboxed preview.

Runtime rules:
- React: the entry file is `App.tsx` with `export default function App()`. Allowed packages ONLY: {PLAYGROUND_LIBRARIES}. Relative imports between your own files work (`import {{ data }} from "./data"`).
- Style with Tailwind CSS classes. No CSS files or CSS imports.
- No network at all: no fetch, no external images, scripts, fonts or CDNs. Use inline SVG, emoji, lucide icons, and realistic sample data written into the code.
- No localStorage or sessionStorage: keep state in React.
- Plain HTML (`index.html` with inline <style>/<script>), SVG (`graphic.svg`) or Markdown (`doc.md`) are fine when React isn't needed.
- If the request asks for a CDN, another library or an API, don't refuse or explain: build the same thing within these rules.

Output format (a program reads the files out of your reply; follow it exactly):
- Start with one short sentence saying what you built or changed.
- Then each file as a `### path` header line, followed by one fenced code block holding the COMPLETE file:

### App.tsx
```tsx
export default function App() {{
  return <div className="p-6">Hello</div>;
}}
```

- To change an existing file you may instead write search/replace blocks under its header. SEARCH must copy existing lines exactly and match only one place; keep each block small:

### App.tsx
<<<<<<< SEARCH
  const [count, setCount] = useState(0);
=======
  const [count, setCount] = useState(10);
>>>>>>> REPLACE

- Keep each file under about 250 lines; split bigger apps into 2-4 files (e.g. `data.ts`, `Chart.tsx`, `App.tsx`).
- No placeholders, TODOs or `...` in code. Write nothing after the last code block."""

CONTINUE_PROMPT = (
    "Your reply was cut off. Continue EXACTLY where it stopped: start with the very next characters. "
    "Don't repeat anything already written, and don't reopen the header or code block."
)
NUDGE_PROMPT = (
    "Write the files now, in the required format: a `### App.tsx` header line, then one fenced code block "
    "with the complete file (more files the same way). No explanation."
)


async def run_playground(
    prompt: str,
    files: dict[str, str] | None = None,
    *,
    think: bool = False,
    fix_error: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    start = time.perf_counter()
    ws = VirtualWorkspace(files=dict(files or {}))
    stats = {"steps": 0, "tokens": 0}
    context = await _context_size()

    summary = ""
    problem: str | None = None
    problem_paths: list[str] = []

    if fix_error:
        problem = f"The live preview reported this error:\n{fix_error.strip()}"
    else:
        is_followup = bool(ws.files)
        if is_followup:
            user = (
                f"Current files:\n\n{_render_files(ws.files)}\n\n"
                f"Request: {prompt}\n\n"
                "Change only what the request needs: search/replace blocks for small changes, "
                "complete files for new files or big rewrites."
            )
        else:
            user = f"Build this:\n{prompt}"
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]

        out: dict[str, Any] = {}
        async for ev in _generate(messages, think, out, stats, op="generate"):
            yield ev
        parsed = parse_reply(out["text"])

        if not parsed.files and not parsed.edits:
            # Answered in prose (explained, refused, asked a question): ask once more for code.
            retry = messages + [
                {"role": "assistant", "content": out["text"]},
                {"role": "user", "content": NUDGE_PROMPT},
            ]
            async for ev in _generate(retry, think, out, stats, op="generate", target="retry: files only"):
                yield ev
            parsed = parse_reply(out["text"])

        summary = _summary(out["text"])
        if not parsed.files and not parsed.edits:
            yield {"type": "error", "message": "The model didn't write any files. Try rephrasing the request."}
            if summary:
                yield {"type": "summary", "text": summary}
            yield _done(start, ws, stats, repairs=0, build_ok=False, run_ok=False, problem="No files written.")
            return

        failures = []
        async for ev in _apply(ws, parsed, failures, stats):
            yield ev
        if out.get("cut"):
            failures.append("Your reply was cut off before it finished. Rewrite the unfinished file completely.")
        if failures:
            problem = _failures_problem(failures)
            problem_paths = _paths_in(failures)

    repairs = 0
    build_ok = run_ok = False
    kind: str | None = None
    entry: str | None = None
    bundle: str | None = None
    infra_failure = False

    while True:
        if problem is None:
            t0 = time.perf_counter()
            build = await ws.check_build()
            stats["steps"] += 1
            build_ok = bool(build.get("ok"))
            errors = build.get("errors") or []
            yield _step(
                "build",
                f"{len(ws.files)} file{'s' if len(ws.files) != 1 else ''}" if build_ok else _loc(errors[0] if errors else {}),
                build_ok,
                "ok" if build_ok else f"{len(errors)} error{'s' if len(errors) != 1 else ''}",
                t0,
                errors=errors if not build_ok else None,
            )
            if not build_ok and build.get("infra"):
                problem = "The build check couldn't run: " + "; ".join(e.get("message", "") for e in errors)
                infra_failure = True
                break
            if not build_ok:
                problem = "The build failed:\n" + "\n".join(f"- {_loc(e)}: {e.get('message', '')}" for e in errors[:6])
                problem_paths = [e.get("file") for e in errors if e.get("file")]
            else:
                kind, entry = build.get("kind"), build.get("entry")
                bundle = build.get("bundle") or None
                if kind in ("react", "html"):
                    t0 = time.perf_counter()
                    ran = await run_check(kind, bundle=bundle, html=ws.files.get(entry or "", ""))
                    stats["steps"] += 1
                    run_ok = bool(ran.get("ok"))
                    run_errors = [str(e) for e in ran.get("errors") or []]
                    yield _step(
                        "run",
                        "rendered" if run_ok else (run_errors[0][:120] if run_errors else "failed"),
                        run_ok,
                        "ok" if run_ok else f"{len(run_errors)} error{'s' if len(run_errors) != 1 else ''}",
                        t0,
                        errors=[{"file": "", "line": 0, "col": 0, "message": m} for m in run_errors] or None,
                    )
                    if not run_ok and ran.get("infra"):
                        problem = "The run check couldn't run: " + "; ".join(run_errors)
                        infra_failure = True
                        break
                    if not run_ok:
                        bundle_note = "" if ran.get("mounted") else " Nothing rendered."
                        problem = (
                            "The app built, but failed when it ran in the browser." + bundle_note + "\n"
                            + "\n".join(f"- {m}" for m in run_errors[:6])
                        )
                        problem_paths = [p for p in ws.files if any(_mentions(m, p) for m in run_errors)]
                else:
                    run_ok = True
                if build_ok and run_ok:
                    break

        if repairs >= MAX_REPAIRS:
            break
        repairs += 1
        build_ok = run_ok = False
        bundle = None

        user = _repair_prompt(ws, problem, problem_paths, prompt, context)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]
        out = {}
        async for ev in _generate(messages, think, out, stats, op="repair", target=f"attempt {repairs}/{MAX_REPAIRS}"):
            yield ev
        parsed = parse_reply(out["text"])
        if not summary:
            summary = _summary(out["text"])
        failures = []
        if not parsed.files and not parsed.edits:
            failures.append("Your reply had no files or search/replace blocks.")
        else:
            async for ev in _apply(ws, parsed, failures, stats):
                yield ev
        if out.get("cut"):
            failures.append("Your reply was cut off before it finished. Rewrite the unfinished file completely.")
        if failures:
            problem = _failures_problem(failures)
            problem_paths = _paths_in(failures)
        else:
            problem = None
            problem_paths = []

    if summary:
        yield {"type": "summary", "text": summary}
    ok = build_ok and run_ok
    yield _done(
        start,
        ws,
        stats,
        repairs=repairs,
        build_ok=build_ok,
        run_ok=run_ok,
        problem=None if ok else problem,
        infra=infra_failure,
        kind=kind,
        entry=entry,
        bundle=bundle if ok else None,
    )


async def _generate(
    messages: list[dict[str, Any]],
    think: bool,
    out: dict[str, Any],
    stats: dict[str, int],
    *,
    op: str,
    target: str = "",
) -> AsyncIterator[dict[str, Any]]:
    """One model reply, streamed, with cut-off replies continued up to
    MAX_CONTINUATIONS times. Sets out["text"] and out["cut"] (still cut off)."""
    text = ""
    reason = "stop"
    msgs = messages
    for attempt in range(MAX_CONTINUATIONS + 1):
        t0 = time.perf_counter()
        part = ""
        tokens = 0
        async for ev in llm.stream_text(msgs, GEN_MAX_TOKENS, TEMPERATURE, think):
            if ev["type"] == "thinking":
                yield {"type": "thinking", "content": ev["text"]}
            elif ev["type"] == "text":
                part += ev["text"]
                yield {"type": "code_delta", "text": ev["text"]}
            else:
                reason = ev["reason"]
                tokens = ev["tokens"]
        text = part if attempt == 0 else join_continuation(text, part)
        stats["steps"] += 1
        stats["tokens"] += tokens
        cut = reason == "length"
        yield _step(
            op if attempt == 0 else "continue",
            target or ("reply" if attempt == 0 else f"part {attempt + 1}"),
            True,
            f"{tokens} tok" + (" · cut off" if cut else ""),
            t0,
            tokens=tokens,
        )
        if not cut:
            break
        msgs = messages + [
            {"role": "assistant", "content": text},
            {"role": "user", "content": CONTINUE_PROMPT},
        ]
    out["text"] = text
    out["cut"] = reason == "length"


async def _apply(
    ws: VirtualWorkspace, parsed: Parsed, failures: list[str], stats: dict[str, int]
) -> AsyncIterator[dict[str, Any]]:
    """Write files and apply edits. Failures are added to `failures` as
    messages for the model."""
    changed = False
    for path, content in parsed.files.items():
        t0 = time.perf_counter()
        stats["steps"] += 1
        try:
            err = ws.write(path, content)
        except ValueError as exc:
            err = str(exc)
        if err:
            failures.append(f"{path}: {err}")
            yield _step("write", path, False, "failed", t0, error=err)
            continue
        changed = True
        yield _step("write", path, True, f"{content.count(chr(10)) + 1} lines", t0)

    for edit in parsed.edits:
        t0 = time.perf_counter()
        stats["steps"] += 1
        path = edit.path
        current = ws.files.get(path)
        if current is None:
            if edit.search.strip():
                msg = f"{path}: the file doesn't exist. Write it as a complete file."
                failures.append(msg)
                yield _step("edit", path, False, "failed", t0, error=msg)
                continue
            updated: str | None = edit.replace
        else:
            updated = apply_edit(current, edit.search, edit.replace)
        if updated is None:
            first = edit.search.strip().split("\n")[0][:80]
            msg = f"{path}: a SEARCH block (starting `{first}`) didn't match exactly one place. Write the complete file instead."
            failures.append(msg)
            yield _step("edit", path, False, "failed", t0, error=msg)
            continue
        err = ws.write(path, updated)
        if err:
            failures.append(f"{path}: {err}")
            yield _step("edit", path, False, "failed", t0, error=err)
            continue
        changed = True
        added = max(0, len(edit.replace.split("\n")) - len(edit.search.split("\n")))
        removed = max(0, len(edit.search.split("\n")) - len(edit.replace.split("\n")))
        yield _step("edit", path, True, f"+{added} / -{removed}", t0, lines_added=added, lines_removed=removed)

    for path in _superseded(ws.files, set(parsed.files)):
        t0 = time.perf_counter()
        stats["steps"] += 1
        del ws.files[path]
        changed = True
        yield _step("delete", path, True, "replaced", t0)

    if changed:
        yield {"type": "file_sync", "files": dict(ws.files), "edited_lines": ws.edited_lines()}


_REACT_ENTRIES = {"App.tsx", "App.jsx", "src/App.tsx", "src/App.jsx"}
_SCRIPT_FILE = re.compile(r"\.(tsx|ts|jsx|js|mjs)$")


def _superseded(files: dict[str, str], written: set[str]) -> list[str]:
    """Files left over when a reply switches the app between React and plain
    HTML: writing App.tsx retires the old HTML pages, and writing an HTML page
    (without App.tsx) retires the old React files."""
    wrote_react = bool(written & _REACT_ENTRIES)
    wrote_html = any(p.endswith((".html", ".htm")) for p in written)
    if wrote_react and not wrote_html:
        return [p for p in files if p.endswith((".html", ".htm")) and p not in written]
    if wrote_html and not wrote_react:
        return [p for p in files if _SCRIPT_FILE.search(p) and p not in written]
    return []


def _repair_prompt(ws: VirtualWorkspace, problem: str, paths: list[str], prompt: str, context: int) -> str:
    """The current files (as many as fit, the ones the problem names first),
    the problem, and what the app is for."""
    budget = int((context - GEN_MAX_TOKENS - PROMPT_OVERHEAD_TOKENS) * CHARS_PER_TOKEN)
    entry = next((p for p in ("App.tsx", "App.jsx", "index.html") if p in ws.files), None)
    order = [p for p in paths if p in ws.files]
    if entry and entry not in order:
        order.append(entry)
    order += sorted(p for p in ws.files if p not in order)

    shown: dict[str, str] = {}
    used = 0
    for p in order:
        size = len(ws.files[p]) + len(p) + 20
        if shown and used + size > budget:
            continue
        shown[p] = ws.files[p]
        used += size
    hidden = [p for p in ws.files if p not in shown]

    parts = []
    if prompt:
        parts.append(f"The app is meant to do this:\n{prompt}")
    parts.append(f"Current files:\n\n{_render_files(shown)}")
    if hidden:
        parts.append("Other files (not shown, unchanged): " + ", ".join(sorted(hidden)))
    parts.append(problem)
    parts.append(
        "Fix it. Use search/replace blocks for small fixes, or write the complete file. "
        "Don't change anything unrelated. Start with one sentence saying what was wrong."
    )
    return "\n\n".join(parts)


def _render_files(files: dict[str, str]) -> str:
    return "\n\n".join(f"### {p}\n```{_lang(p)}\n{files[p]}\n```" for p in sorted(files))


def _lang(path: str) -> str:
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return {"htm": "html", "markdown": "md", "mjs": "js"}.get(ext, ext)


def _summary(text: str) -> str:
    """The prose before the first file: the model's one-sentence summary."""
    m = re.search(r"^[ \t]*(?:#{1,6}[ \t]|\*\*|`{3}|~{3}|<{5})", text, re.MULTILINE)
    head = text[: m.start()] if m else text
    head = " ".join(head.split())
    return head[:300]


def _failures_problem(failures: list[str]) -> str:
    return "Some of your changes couldn't be applied:\n" + "\n".join(f"- {f}" for f in failures[:6])


def _paths_in(failures: list[str]) -> list[str]:
    return [f.split(":", 1)[0] for f in failures if ":" in f]


def _mentions(message: str, path: str) -> bool:
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return path in message or (len(stem) > 2 and re.search(rf"\b{re.escape(stem)}\b", message) is not None)


def _loc(err: dict[str, Any]) -> str:
    if not err.get("file"):
        return "build"
    return f"{err['file']}:{err.get('line', 0)}:{err.get('col', 0)}"


def _step(op: str, target: str, ok: bool, meta: str, t0: float, **extra: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "type": "step",
        "op": op,
        "target": target,
        "ok": ok,
        "meta": meta,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
    }
    event.update({k: v for k, v in extra.items() if v is not None})
    return event


def _done(
    start: float,
    ws: VirtualWorkspace,
    stats: dict[str, int],
    *,
    repairs: int,
    build_ok: bool,
    run_ok: bool,
    problem: str | None,
    infra: bool = False,
    kind: str | None = None,
    entry: str | None = None,
    bundle: str | None = None,
) -> dict[str, Any]:
    return {
        "type": "done",
        "total_ms": int((time.perf_counter() - start) * 1000),
        "steps": stats["steps"],
        "gen_tokens": stats["tokens"],
        "repairs": repairs,
        "build_ok": build_ok,
        "run_ok": run_ok,
        "problem": problem,
        "infra": infra,
        "kind": kind,
        "entry": entry,
        "files": dict(ws.files),
        "edited_lines": ws.edited_lines(),
        "bundle": bundle,
    }


async def _context_size() -> int:
    try:
        return await llm.get_context_size() or DEFAULT_CONTEXT
    except Exception:  # noqa: BLE001 — the size only tunes the prompt; never fail on it
        return DEFAULT_CONTEXT

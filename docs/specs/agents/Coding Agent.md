# Coding Agent

Dec 10, 2026 (updated Dec 19, 2026) · @Matthew Herradura

Status: built Dec 10, 2026 (`454a0b9`) as the engine behind `/playground` only: `backend/app/agents/coding.py`, `backend/app/tools/workspace.py`, `frontend/scripts/check-playground-build.mjs`. It isn't registered with the orchestrator, and nothing is saved. The steps in §7 are done except the exit check. Known gaps are in [Playground](../Playground.md) §12.5.
Depends on: [Agent Loop](../Agent%20Loop.md) (the loop, `Steps`, the trace), [Playground](../Playground.md) (offline runtime, CSP iframe, `previewFrame.ts`)
Related: [Orchestrator](../Orchestrator.md), [Pages](../Pages.md)

`coding_agent` generates and iterates on frontend UIs and standalone code inside a **virtual multi-file workspace**, using a **write → check → edit** tool loop. It replaces Playground's one-shot full-file generation and full-file `Fix error` rewrites.

## 1. Why a loop (and a virtual file space)

Playground v2 sends one prompt and expects one complete `App.tsx` back. When a UI grows past ~400–500 lines, two things break:

1. **Output truncation (`CUT OFF (length)`):** emitting a 1,500+ line app in one completion hits context/output limits or drifts into repetition, chopping the file mid-expression (`Unexpected token (1752:9)`).
2. **Full-file `Fix error` rewrites:** handing the whole broken file back and asking for *"the whole corrected file"* spends 2× the context (old file in + full rewrite out), often truncating again on the fix.

A small model-loop agent over a **virtual file space** fixes both without needing Docker, a shell, or Qwen Code:

- **Smaller writes:** the model splits data, components, and the entry shell across 2–5 small files (`data.ts`, `VramChart.tsx`, `App.tsx`), each ~100–300 lines.
- **Surgical edits:** `edit_file` patches a broken line or applies a follow-up request in ~100 tokens instead of regenerating 30,000 tokens.
- **Self-repair before preview:** `check_build` validates syntax, imports, and relative links across the virtual files and returns the exact error to the loop so the agent fixes it before handing the preview to the user.

## 2. What it's for

| Request | Typical path |
|---|---|
| "Build an interactive VRAM calculator comparing Qwen3.6 and Qwen4" | `write_file(data.ts)` → `write_file(VramChart.tsx)` → `write_file(App.tsx)` → `check_build()` → done |
| *(Follow-up)* "Add a 64k context preset and highlight the 16 GB line" | `list_files()` → `read_file(data.ts)` → `edit_file(data.ts)` → `edit_file(VramChart.tsx)` → `check_build()` → done |
| *(Compile error in `VramChart.tsx:84`)* | `read_file(VramChart.tsx, 70, 98)` → `edit_file(VramChart.tsx)` → `check_build()` → done |
| *(Runtime crash reported from iframe)* | User clicks **Fix error** (or auto-fix pass) → `read_file` around stack line → `edit_file` → `check_build()` |

Not for: shell commands, arbitrary `npm install`, backend services, or editing git repositories. Those belong to a later containerized workspace runner (e.g. a locked-down Qwen Code sidecar, §6).

## 3. Virtual file space

A workspace is a flat map of relative paths to UTF-8 text: `dict[str, str]` (in-memory per session in `/playground`; persisted as JSONB on `artifacts` in Playground v3).

**Conventions and caps:**
- Entry file is `App.tsx` (for React), `index.html` (for plain HTML), `graphic.svg`, or `doc.md`.
- Relative paths only (`data.ts`, `components/Chart.tsx`); no `..`, no leading `/`.
- Soft caps to keep local-model context predictable: **max 12 files**, **max 60 KB per file**, **max 200 KB total**.

**Bundling into the existing CSP iframe (as built):**
The design was to compile each file in the browser and link relative imports with per-file `blob:` URLs. What was built does the bundling on the backend instead:

- `check_build` pipes the file map as JSON to `frontend/scripts/check-playground-build.mjs`, a Node script that runs esbuild in memory with a virtual-FS plugin (no files touch disk, 15 s timeout). Relative imports resolve with the usual extensions and `index` files; runtime packages stay external; `.css` imports become empty modules; unknown packages and missing files are errors with `file:line:col`. It also checks that the entry has a default export.
- On success it returns one ESM bundle, which the `done` event carries to the page. `previewFrame.ts` routes its `lucide-react` imports through the Proxy and renders it inline in the iframe. If there's no bundle, the page falls back to compiling each file with sucrase itself.
- If `node` or the script is missing, `check_build` returns `ok` with a warning, so the loop isn't blocked; the page's own compile then catches errors.
- The iframe keeps the same `sandbox="allow-scripts allow-modals allow-forms"` and `connect-src 'none'` CSP, and only the bundled runtime (`react`, `lucide-react`, `recharts`) is allowed.

## 4. Tools

| Tool | Arguments | Returns | Notes |
|---|---|---|---|
| `list_files` | *(none)* | List of `{ path, lines, bytes }` | Cheap orientation; always included in the system/state header so the model rarely has to call it |
| `read_file` | `path`, `start_line?`, `end_line?` | Numbered lines (`12: ...`), capped at 200 lines per call | Lets the model inspect only the region around an error |
| `write_file` | `path`, `content` | `{ ok, path, lines }` | Creates or replaces a file. Encouraged for initial creation and small modules |
| `edit_file` | `path`, `old_str`, `new_str` | `{ ok, path, lines_added, lines_removed }` or `"old_str not found / not unique"` | Surgical search-and-replace. Preferred for all fixes and follow-up edits |
| `delete_file` | `path` | `{ ok, path }` | Removes an unused file |
| `check_build` | *(none)* | `{ ok: true, kind, entry, files, bundle }` or `{ ok: false, errors: [{ file, line, col, message }] }` (the bundle is stripped before the result goes back to the model) | Runs syntax + import + relative-link validation across all virtual files |

### Context hygiene (important for 16k–64k local models)

A multi-step tool loop can fill a 16k window quickly if old file bodies stay verbatim in the message history:
- **Workspace state is the source of truth.** The prompt header carries the live file tree (`App.tsx (142 lines)`, `data.ts (68 lines)`, `VramChart.tsx (118 lines)`).
- **Compact older tool calls:** before each model call, everything but the last 4 messages is compacted: `write_file` arguments over 240 characters become `<written: N lines>`, and `read_file` results over 500 characters become a note with the line range and "call read_file again if needed".
- **Step cap:** `max_steps = 10` model calls for initial builds (enough for 3–5 files + check + 1–2 fixes); `max_steps = 6` for follow-up edits and fixes (any request that arrives with files). Each call is capped at `STEP_MAX_TOKENS = 6144` at temperature 0.2.

## 5. The agent loop & auto-repair

1. **Plan & write:** the model creates the needed files (1 file for small widgets, 2–5 files for larger apps).
2. **Check:** the model calls `check_build` (and if it finishes without calling it, the harness runs `check_build` automatically before accepting completion).
3. **Auto-repair:** if `check_build` fails, the harness feeds the structured error back into the loop (up to **2 automatic repair attempts**), instructing the model to use `read_file` + `edit_file` rather than rewriting the whole file.
4. **Runtime errors from the iframe:** when the preview renders and `postMessage` reports a runtime crash (e.g., undefined property or Recharts error), the user clicks **Fix error**. That sends `fix_error` with the existing files, and the agent gets the file tree and the error and is told to patch with `read_file` + `edit_file`. There is no automatic runtime-fix pass.
5. **Streaming to the UI:** the backend streams structured events instead of raw tokens: `thinking`, `step` (one per finished tool call), `file_sync` (the file map after each successful write, edit or delete), `summary`, `done` (with the bundle) or `error`, then `end`. Details in [Playground](../Playground.md) §12.3. Model calls themselves aren't streamed, so nothing shows while a step is generating.

If the loop hits its step cap with unchecked edits, the harness runs one last `check_build` and reports the result without repairing it.

## 6. Safety & later upgrade path

- **No shell, no filesystem access, no network.** Everything stays inside the virtual file map and Playground's opaque-origin CSP iframe.
- **If full-stack / `npm` / bash is ever needed later:** the same `list_files` / `read_file` / `write_file` / `edit_file` / `check_build` surface (or a delegated Qwen Code sidecar) can sit behind a single locked-down Docker container (`--cap-drop=ALL`, non-root, pre-baked `node_modules`, no internet egress, no host Docker socket) that runs `vite build` and returns a single HTML/JS bundle to the exact same iframe.

## 7. Build order and exit check

Steps 1–4 were built Dec 10, 2026 (`454a0b9`), with step 1 done as a backend esbuild bundle instead of per-file blob URLs (§3). Step 5 hasn't been run as a recorded check.

1. **Virtual multi-file compiler in `previewFrame.ts`:** compile a `Record<string, string>` file map with `sucrase` + `es-module-lexer` and resolve relative imports via per-file blob URLs in the iframe's import map. Test offline in headless Chrome with a 3-file React app.
2. **Backend `check_build` + virtual workspace tools:** implement the 6 tools in `backend/app/tools/workspace.py` (with a lightweight JS/TS syntax & import validator, or delegating the check to a small Node/esbuild helper).
3. **Streaming `coding_agent` endpoint for `/playground`:** replace one-shot `/api/playground` (or add `/api/playground/run`) with the model loop emitting structured step/file events and accepting an existing `files` map for follow-up edits.
4. **Refined Playground UI:** build the Preview-first layout, file tabs, compact agent step trace, and iterative follow-up composer ([Playground](../Playground.md) §12).
5. **Exit check:** replay prompts that previously hit `CUT OFF (length)` or failed on `Fix error` — verify they split cleanly, self-repair compile errors via `edit_file`, and apply follow-up edits in under ~500 generated tokens.

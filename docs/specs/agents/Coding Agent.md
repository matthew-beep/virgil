# Coding Agent (Playground pipeline)

Dec 10, 2026 · @Matthew Herradura · rewritten Dec 13, 2026

Status: **built** for `/playground` (stateless, nothing saved). Replaces the Dec 10 design, a model-driven `write_file` / `edit_file` / `check_build` tool loop, which was unreliable on the local model (§1).
Depends on: [Playground](../Playground.md) (offline runtime, CSP iframe)
Related: [Orchestrator](../Orchestrator.md), [Pages](../Pages.md)

The Playground turns a prompt into a small frontend app that has **already built and run** before the user sees it. The model only writes code. The server drives every step: **generate → build → run → repair**.

## 1. Why not a tool loop

The first version let the model drive: it called `write_file`, `read_file`, `edit_file` and `check_build` as JSON tool calls and decided when it was done. In practice, on Qwen via llama-server:

- **Code inside JSON breaks.** Whole files passed as escaped JSON strings got cut off at the step's token cap, producing invalid JSON or a tool call llama-server couldn't parse, which ended the turn early.
- **The model stops at the wrong time.** It explained or refused in prose (e.g. when asked for a CDN) and the loop ended with no files; or it gave up after its own failed `check_build`, which also used up the harness's repair budget.
- **"Builds" isn't "runs".** esbuild catches syntax and import errors, not `undefined is not a function`. Crashes only showed up in the iframe, and the in-browser fallback compile (blob: imports) failed in the opaque-origin sandbox on its own.
- **Edits missed.** `read_file` returned `12: ...` numbered lines that the model copied into `old_str`; history compaction showed it `<written: N lines>` placeholders that it sometimes imitated.

## 2. The pipeline

`backend/app/agents/playground_pipeline.py`, called by `POST /api/playground`.

1. **Generate.** One streamed completion. The model writes plain text: a one-sentence summary, then each file as a `### path` header and a fenced code block (or search/replace blocks for changes, §3). Follow-ups include the current files; nothing else is kept between requests.
   - **Cut off** (`finish_reason == "length"`): the server asks it to continue from exactly where it stopped, up to 2 times, and joins the parts (`join_continuation` drops repeated lines and reopened fences).
   - **No files** (it answered in prose): one nudge, "write the files now".
2. **Apply.** Whole files are written; search/replace edits are applied. When a reply switches the app between React and plain HTML, the old entry files are deleted. Failed edits become the problem for the next repair, which asks for the whole file.
3. **Build.** `frontend/scripts/check-playground-build.mjs`: esbuild over the virtual files, only the offered packages allowed, then static `lucide-react` imports rewritten to read from the runtime's Proxy (unknown icon names render a fallback). Returns `file:line:col` errors, or the final bundle.
4. **Run.** `frontend/scripts/run-playground.mjs`: headless Chromium (Playwright) loads the bundle in the same document, CSP and runtime the iframe uses (`frontend/lib/playground/document.mjs`), and reports uncaught errors, CSP blocks, and whether anything rendered into `#root`. About 0.8 s.
5. **Repair.** On a build or run failure: a fresh prompt with the app's purpose, the current files (the ones the error names first, as many as fit the context), and the error. The model answers with search/replace blocks or whole files; then back to step 3. At most **3 repairs**.

The turn ends with `done`: `build_ok`, `run_ok`, the files, the checked `bundle` (only if it built and ran), and `problem` (why not, if it didn't). If the checker itself can't run (no Node, no Chromium, missing runtime files) the pipeline stops with `infra: true` instead of asking the model to fix it.

**Fix error** (a crash after interaction in the live iframe) sends the error and the files; the pipeline goes straight to step 5.

## 3. Formats

Files:

````
### App.tsx
```tsx
export default function App() { ... }
```
````

Edits:

```
### App.tsx
<<<<<<< SEARCH
  const [count, setCount] = useState(0);
=======
  const [count, setCount] = useState(10);
>>>>>>> REPLACE
```

`backend/app/agents/file_blocks.py` parses both. Headers may also be `## \`App.tsx\``, `**App.tsx**` or `File: App.tsx`; a lone unlabeled block goes to the default file for its language. SEARCH matches exactly first, then with `N: ` line-number prefixes removed, then line by line ignoring indentation (the replacement is re-indented to fit). A SEARCH that matches zero or several places fails.

## 4. Events (SSE)

| Event | When |
|---|---|
| `code_delta` `{text}` | The model's reply as it streams (the UI shows the tail in the preview pane) |
| `thinking` `{content}` | Thinking text, when Think is on |
| `step` `{op, target, ok, meta, errors?}` | Each finished step: `generate`, `continue`, `repair`, `write`, `edit`, `delete`, `build`, `run` |
| `file_sync` `{files, edited_lines}` | After files change |
| `summary` `{text}` | The model's one-sentence summary |
| `done` | Always last (fields in §2) |

## 5. Workspace limits

Relative paths only (no `..`, no leading `/`); at most 12 files, 60 KB per file, 200 KB in all. Entry: `App.tsx` (React), else `index.html`, `*.svg`, `*.md`.

## 6. Testing

- `backend/tests/test_file_blocks.py`: parsing, continuation joins, edit matching.
- `backend/tests/test_playground_pipeline.py`: the pipeline with a scripted model and the real build and run checks (skipped without Node).
- `backend/scripts/playground_eval.py`: fixed prompts against the real model (counter, dashboard, multi-file kanban, lucide-heavy settings page, CDN request, plain-HTML game, follow-up edit, runtime fix). Dec 13, 2026: 9/9 ended in a working preview, 2 needing one repair.

## 7. Requirements and later

- Node, the frontend's `node_modules` (esbuild, es-module-lexer, playwright) and Playwright's Chromium (`npx playwright install --only-shell chromium`) on the machine running the backend. Deploying on central needs these in the backend's image, or a separate check service.
- Each run check launches a browser (~0.5 s of the 0.8 s). A long-lived browser would make it faster if that ever matters.
- Saved, versioned artifacts and use from chat are [Playground](../Playground.md) §13 (v3).

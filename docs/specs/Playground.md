# Playground

Dec 9, 2026 (updated Dec 19, 2026) · @Matthew Herradura

Status: v1 (PR #7), **v2: offline previews** (§3–§10) and **v2.5: virtual file space, `coding_agent` loop and refined UI** (§12, built Dec 10, 2026 in `454a0b9`) are built. `/playground` is linked from the sidebar and runs `coding_agent` over a stateless multi-file workspace, rendered in the CSP iframe against a local runtime bundled from `node_modules`. Known gaps in v2.5 are in §12.5. **v3: Saved Artifacts & Split-Pane Stage** (§13) is drafted, not built. Open questions are in §14.
Related: [Frontend Architecture](Frontend%20Architecture.md), [Paper and Key](Paper%20and%20Key.md), [Pages](Pages.md), [Agent Loop](Agent%20Loop.md), [Coding Agent](agents/Coding%20Agent.md), [Image Chat](Image%20Chat.md)

A test bench for code generation: one prompt in, one file out, rendered next to the raw output. Nothing is saved. It exists to learn how well the local model writes UI code before artifacts come to the main chat.

## 1. What v1 does

- `POST /api/playground` (`backend/app/api/playground.py`) streams one reply as SSE with its own system prompt. No job, conversation or database.
- `frontend/app/playground/` detects the kind from the fence tag, then the content (HTML, React JSX/TSX, SVG, Markdown, or code only), and renders it in an `srcdoc` iframe with `sandbox="allow-scripts"` and no `allow-same-origin`: an opaque origin that can't reach Virgil.
- React previews load Babel, React (via an import map to esm.sh) and the Tailwind Play CDN. Any other bare import is fetched from esm.sh. Errors come back by `postMessage`.

## 2. Problems with v1

1. **Needs the internet.** Every React preview downloads ~3 MB from three CDNs.
2. **Prompt and runtime disagree.** The prompt says "import only from react, style inline"; the runtime offers Tailwind and any npm package. The model is told not to use what works.
3. **Import rewriting is a regex.** `import "./styles.css"` crashes the preview, and import-shaped text in comments or strings can be rewritten.
4. **Generated code can reach any website.** It can't reach Virgil, but nothing stops `fetch("https://…")`.
5. **`localStorage` throws.** An opaque origin has no storage; generated apps that save state crash on load, and the prompt doesn't warn the model.
6. **No way back from an error** except editing the prompt and regenerating.

## 3. v2 in one paragraph

Compile in the page, not the iframe. Serve a fixed set of libraries from Virgil itself. Tell the model exactly what that set is. Lock the iframe down with a CSP so it can load only from Virgil and connect nowhere. Add a **Fix error** button that hands the error back to the model.

## 4. The runtime: built from node_modules, served by Next

**Libraries:** `react`, `react-dom/client`, `react/jsx-runtime`, `lucide-react`, `recharts`, plus Tailwind. Versions come from `package.json`, so the preview's React is the app's React (19.3.0).

**Build:** `frontend/scripts/build-playground-runtime.mjs`, run by `predev` and `prebuild`:

- esbuild, ESM, code splitting, minified, into `frontend/public/playground-runtime/`. Splitting puts React in one shared chunk, so `recharts` and the component use the same copy.
- React is CommonJS, and esbuild can't turn `export *` of a CommonJS module into named exports. The script writes a small entry for each React module that lists its exports by reading `Object.keys(require("react"))` at build time.
- `recharts` ships ESM, so its entry is `export * from "recharts"`. `lucide-react` is wrapped by `frontend/scripts/lucide-runtime.mjs`, which restores brand icons removed in v1 (`Github`, `Linkedin`, `Twitter`, etc.) and exports a default Proxy resolving aliases, single-edit typos, or a neutral fallback so a missing icon never breaks ESM linking.
- It also copies `@tailwindcss/browser` (Tailwind v4's in-browser build, one classic script) into the same folder.
- The output is generated, so it's gitignored.

**Serving:** the iframe's origin is `null`, so module scripts from Virgil are cross-origin requests. `next.config.ts` adds `Access-Control-Allow-Origin: *` to `/playground-runtime/:path*`. These are public copies of open-source libraries, so this is safe.

**New dependencies (dev only):** `esbuild`, `lucide-react`, `recharts`, `@tailwindcss/browser`. **App dependencies:** `sucrase` and `es-module-lexer` (§5), loaded only on `/playground` via dynamic `import()`.

**Sizes:** ~2.1 MB for the whole runtime, most of it `lucide-react` (every icon) and `recharts`. It's local and cached after the first preview. If `lucide-react` turns out to be too big, ship it per-icon instead (§12).

## 5. Compiling: sucrase + es-module-lexer, in the page

`previewFrame.ts` gains `compile(code)`, run in the parent before the iframe is built:

1. **sucrase** with `transforms: ["typescript", "jsx"]`, `jsxRuntime: "automatic"`, `production: true`. It keeps the ESM imports and adds `react/jsx-runtime`. A syntax error throws with a line and column; it's shown in the preview pane, and the iframe isn't built at all.
2. **es-module-lexer** parses the output (it parses JS, not JSX, so it runs after sucrase). For each import, by its exact position:
   - `lucide-react` (and `lucide-react/icons/*`): static imports are rewritten to read through `lucide-react`'s default Proxy (`lucide-runtime.mjs`) so missing/renamed/typo'd icon names never fail ESM linking.
   - `react`, `react-dom`, `react-dom/client`, `react/jsx-runtime`, `recharts`: left alone. The import map resolves them.
   - Ending in `.css`: the whole statement is removed. Tailwind already covers styling.
   - Relative (`./Button`): error "Only one file is supported."
   - Any other package: error "`date-fns` isn't available. Available: react, lucide-react, recharts."
3. The result goes into the iframe as before: blob URL, `import()`, mount the default export with `createRoot`, and `onUncaughtError` reports render crashes.

Babel and the regex leave the iframe entirely. Compile errors now come from the page itself, so they're reported even if the iframe never loads.

## 6. The iframe's CSP

A `<meta http-equiv="Content-Security-Policy">` first thing in `<head>` of every preview document (HTML, React, SVG). `ORIGIN` is `window.location.origin` at runtime, so it works on `localhost:3000` and over Tailscale alike:

```
default-src 'none';
script-src  ORIGIN 'unsafe-inline' blob:;
style-src   'unsafe-inline' ORIGIN;
img-src     data: blob:;
font-src    data:;
connect-src 'none';
```

- `'unsafe-inline'` is needed: generated HTML has inline scripts, the React document has its inline bootstrap, and Tailwind v4 injects a `<style>`.
- `blob:` is for the compiled module.
- `connect-src 'none'` blocks `fetch`, XHR and WebSocket. Images and fonts are limited to `data:`/`blob:`, so image URLs can't leak data either.
- For HTML pages the model would otherwise pull in from CDNs (Chart.js and so on), the CSP blocks those scripts. The prompt (§7) tells it not to, and the block shows up as an error rather than failing silently.

The iframe keeps `sandbox="allow-scripts allow-modals allow-forms"` without `allow-same-origin`; the CSP is a second layer on top of that, not a replacement.

## 7. The prompt says exactly what exists

`PLAYGROUND_PROMPT` is rewritten to match the runtime:

- **React:** a single `jsx` file with `export default function App()`. Available imports: `react`, `lucide-react`, `recharts`, nothing else. Style with Tailwind classes. No `localStorage`/`sessionStorage` (keep state in React). No network requests, no external images: use inline SVG, emoji or CSS.
- **HTML:** a full document with inline `<style>`/`<script>`, no external scripts, stylesheets or images.
- **SVG** and **Markdown** unchanged.
- One file, complete, no placeholders.

The exact package list lives in one place in the backend and in one place in `previewFrame.ts`. A comment in each names the other, since they have to match.

## 8. Fix error

*Superseded by v2.5 (§12.3): the request now carries `fix_error` and the current `files`, and the agent patches with `edit_file` instead of returning the whole file. Kept as the v2 record.*

When the preview shows an error, a **Fix error** button appears next to it. Still stateless:

- `PlaygroundRequest` gains an optional `fix: { code, error }`.
- The backend then sends four messages: system, the original prompt, the previous code as the assistant's turn, and a user turn: "That failed with: `<error>`. Return the whole corrected file."
- The page streams the new reply in place of the old, exactly like Generate. The stats line marks the run as a fix, so you can tell first tries from repairs.

## 9. Files

| File | Change |
|---|---|
| `frontend/scripts/build-playground-runtime.mjs` | New: esbuild bundle and Tailwind copy (§4) |
| `frontend/scripts/lucide-runtime.mjs` | New: `lucide-react` Proxy wrapper with restored brand icons, aliases, typo matching, and fallback (§4) |
| `frontend/package.json` | Dependencies; `predev`/`prebuild` scripts |
| `.gitignore` | `frontend/public/playground-runtime/` |
| `frontend/next.config.ts` | CORS header for the runtime folder |
| `frontend/components/shell/Sidebar.tsx` | Link to `/playground` |
| `frontend/app/playground/previewFrame.ts` | `compile()`, local import map, CSP, no Babel/esm.sh/CDN |
| `frontend/app/playground/PlaygroundView.tsx` | Compile before framing; Fix error button |
| `frontend/app/playground/Playground.css` | Error bar layout and Fix error button |
| `frontend/lib/api/playground.ts` | `fix` field on `PlaygroundRequest` |
| `backend/app/api/playground.py` | New prompt; `fix` field |

## 10. Testing

Same headless-Chrome harness as v1 (a parent page holding the sandboxed iframe, checking what the frame reports):

- **Offline:** run Chrome with `--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE localhost"`. A component using `useState`, a `lucide-react` icon, a `recharts` chart and Tailwind classes must render with a correct computed colour.
- **Imports:** `import "./x.css"` is dropped and the component renders; `import { format } from "date-fns"` gives the "isn't available" error; `import Button from "./Button"` gives the one-file error.
- **CSP:** `fetch("https://example.com")` and `<img src="https://…">` are blocked and reported; an HTML page with a CDN `<script>` reports the block.
- **Errors:** a syntax error is reported by `compile()` with a line number; a runtime crash is reported from the frame.
- **Fix error** end to end against llama-server with a deliberately broken prompt.
- `npx tsc --noEmit`, and a backend import check.

## 11. Adding a library (e.g. `three`)

Every library offered to generated React code lives in five places that have to stay in sync:

1. **Install as a devDependency** in `frontend/` (`npm --prefix frontend install -D <pkg>`). Runtime libraries are only needed at build time for esbuild.
2. **Add an entry** in `frontend/scripts/build-playground-runtime.mjs`: `export * from "<pkg>";` for ESM packages, or `commonJsEntry("<pkg>")` for CommonJS. With `splitting: true`, sub-entries (like addons) share the core chunk automatically.
3. **Allow and map it** in `frontend/app/playground/previewFrame.ts`: add each import specifier to `LIBRARIES` (pointing at its file in `/playground-runtime/`) and add the package name to `OFFERED`.
4. **Allow it in the build check** in `frontend/scripts/check-playground-build.mjs`: add each specifier to `DEFAULT_ALLOWED` and the package name to `offered` (the error text `check_build` returns to the agent).
5. **Tell the model** in `backend/app/agents/coding.py`: add it to `PLAYGROUND_LIBRARIES` (which feeds `SYSTEM_PROMPT`).

Then rebuild `frontend/public/playground-runtime/` with `npm --prefix frontend run prebuild` (or restart `npm run dev`).

### Notes for `three` (Three.js)

- **Addons (`OrbitControls`):** models routinely import `OrbitControls` from either `three/addons/controls/OrbitControls.js` or `three/examples/jsm/controls/OrbitControls.js`. Add one shared entry (`"three-orbit-controls": 'export * from "three/examples/jsm/controls/OrbitControls.js";'`) and map both specifiers in `LIBRARIES` to `three-orbit-controls.js`.
- **Sandbox & CSP:** WebGL and procedural textures (`CanvasTexture`, `DataTexture`) work under the existing `sandbox="allow-scripts"` and CSP with no changes. External `.glb`, HDRI, and image URLs remain blocked by `connect-src 'none'` and `img-src data: blob:`.
- **React vs HTML:** only React previews get the `<script type="importmap">` today — components mount `THREE.WebGLRenderer` in `useRef`/`useEffect` and dispose on unmount. If plain `html` previews should also `import * as THREE from "three"`, inject the import map into HTML documents too.
- **Size:** `three` adds ~650 KB minified to the local, cached runtime folder.

## 12. v2.5: Virtual File Space, `coding_agent` Loop & Refined UI

Drafted and built Dec 10, 2026 (`454a0b9`). §12.1–12.2 are the design; §12.3–12.5 describe what was built and where it falls short. The agent itself is specced in [Coding Agent](agents/Coding%20Agent.md).

![Refined Playground concept](mockups/playground-agent-concept.png)

*Concept: Preview-first stage with Preview / Code / Split toggle and virtual file tabs, a compact agent step trace on the left (showing multi-file creation and a surgical auto-fix), and an iterative follow-up composer. Source: `mockups/playground-agent-concept.html` (interactive in a browser; rendered with headless Chrome at 1600×960, scale 2).*

### 12.1 Why v2.5 before v3

Testing v2 on larger interactive UIs surfaced two recurring failure modes:
- **Length truncation (`CUT OFF (length)`):** one-shot generation of a 1,500+ line `App.tsx` hits context/output caps mid-file and fails `sucrase` compilation.
- **Expensive, fragile fixes:** `FIX_PROMPT` asks the model to *"Return the whole corrected file"*, which doubles context use and often truncates again on the repair pass.

Moving `/playground` onto [Coding Agent](agents/Coding%20Agent.md) (virtual multi-file workspace + `write_file` / `edit_file` / `read_file` / `check_build`) fixes both without introducing Docker or shell execution.

### 12.2 UI refinements

1. **Preview-first stage (`Preview | Code | Split` + file tabs):**
   - Instead of a fixed 50/50 split giving half the screen to raw streaming tokens, the main stage defaults to **Preview** once the build passes.
   - Switching to **Code** or **Split** reveals the virtual workspace's file tabs (`App.tsx`, `data.ts`, `VramChart.tsx`) with line counts, syntax highlighting, and markers for recently edited lines.
2. **Compact agent step trace (replacing the raw output dump):**
   - The left rail (~380px) shows each turn as a concise timeline of tool actions (`write_file data.ts · 68 lines`, `check_build · 1 error`, `edit_file VramChart.tsx · +2 / -1`, `check_build · ok`) with timings and token counts, plus collapsible thinking.
   - Clicking a file step opens that file in the Code/Split view.
3. **Iterative follow-up composer:**
   - Anchored at the bottom of the left rail so follow-ups (*"add a 64k context preset"*, *"make the chart taller"*) edit the existing virtual file space in place via `edit_file` instead of starting over.
   - A **New** action clears the workspace for a fresh prompt; **Fix error** feeds iframe runtime errors back into the same workspace as a targeted repair turn.

### 12.3 What was built

**Request.** `POST /api/playground` (`backend/app/api/playground.py`) takes `{ prompt, think, files, fix_error }`. It's still stateless: `usePlayground` (`frontend/hooks/usePlayground.ts`) holds `files` in React state and sends them back on every follow-up and fix. No job, conversation or database row.

**Loop.** `run_coding_agent` (`backend/app/agents/coding.py`) runs the six workspace tools (`backend/app/tools/workspace.py`) over an in-memory `VirtualWorkspace`. See [Coding Agent](agents/Coding%20Agent.md) §4–§5 for the tools, caps, step limits and auto-repair.

**SSE events**, in order: `thinking` (per model call, when Think is on), `step` (one per tool call: `op`, `target`, `ok`, `meta`, `tokens`, `latency_ms`, plus `errors` for a failed build), `file_sync` (the whole file map and edited lines after each successful write, edit or delete), `summary` (the model's closing sentence), `done` (totals, `build_ok`, final `files`, `edited_lines` and the esbuild `bundle`) or `error`, then `end`.

**Preview.** `check_build` pipes the file map to `frontend/scripts/check-playground-build.mjs`, which bundles it with esbuild in memory (virtual-FS plugin, runtime packages kept external, a generated mount entry) and returns either `file:line:col` errors or one ESM bundle. When the turn ends with a passing build, `previewFrame.ts` takes that bundle, routes `lucide-react` imports through the Proxy, and renders it inline in the same CSP iframe as v2. With no bundle (a failed build, or `node` missing on the backend), it falls back to compiling each file in the page with sucrase and linking relative imports itself. HTML, SVG and Markdown entries render as before.

**UI.** `PlaygroundView.tsx` matches §12.2: a left rail with each turn's step trace (click a file step to open it), thinking, summary and stats (steps, time, tokens, auto-fixes); a composer that edits in place once files exist; **New**; and a stage with Preview/Code/Split, file tabs with line counts and edited-line markers, an error bar with **Fix error**, Re-render, Copy, Download and Expand.

### 12.4 Where it differs from the design

- **Events.** The design named `step_start`, `file_write`, `file_edit` and `build_check`. The build uses one `step` event per finished tool call plus `file_sync`; nothing is emitted while a step is still generating.
- **No streaming inside a step.** Each model call is non-streaming (`llm.complete_with_tools`), so the rail shows only "Working…" while a long `write_file` generates.
- **Runtime fixes are manual.** Compile errors get automatic repairs; iframe runtime errors wait for **Fix error**. There's no automatic runtime-fix pass.
- **No syntax highlighting** in the Code pane; lines are plain text with diff markers.

### 12.5 Known gaps

Found in a review on Dec 18, 2026; none fixed yet.

1. **Truncated tool calls aren't detected.** `complete_with_tools` reports `truncated` when a step hits `STEP_MAX_TOKENS` (6,144), but `coding.py` ignores it. A cut-off `write_file` reaches the model as "Invalid JSON arguments" with no hint to split the file, so it tends to retry the same oversized write.
2. **The auto-repair budget is shared with the model's own checks.** A failed `check_build` the model called itself increments `auto_fixes`, so by the time the harness's final check runs, its repairs may already be spent. The rail's "N auto-fix" count includes these too.
3. **Runtime errors point at the bundle, not the file.** The esbuild bundle has no source map, so a crash reported from the iframe carries bundle line numbers. **Fix error** hands the agent a location it can't find in the workspace.
4. **Follow-ups don't see earlier turns.** Each request sends only the files; the agent gets no earlier prompts or summaries, so vague follow-ups ("make it taller") lack context.
5. **Nothing survives a reload.** The workspace and trace live only in React state.
6. **Separate trace UI.** The rail uses its own `pg-step` rows rather than the shared chat `TurnTrace`.
7. **No tests** for `VirtualWorkspace` or `run_coding_agent` (also noted in [Backend Architecture](Backend%20Architecture.md) §4).

## 13. Later (v3): Saved Artifacts & Split-Pane Stage

> **Dec 19, 2026:** superseded by [Core Model](Core%20Model.md) §6. Saved code becomes a multi-file workspace (`W-12`) instead of a single-file `artifacts` row, and the Playground becomes its renderer. Kept for the pipeline detail until `Workspaces.md` is written.

Drafted Dec 10, 2026; nothing built yet. Evolves the stateless `/playground` test bench into the full **chat → research → code/UI generation → saved artifact** pipeline, integrated with [Pages](Pages.md) and [Agent Loop](Agent%20Loop.md).

### 13.1 End-to-end pipeline

1. **Talk in the persistent chat widget** ([Pages](Pages.md) §6): the user asks for an interactive UI, visualization, or standalone code file (e.g. *"look up Qwen4 vs Qwen3.6 VRAM numbers and build me an interactive calculator"*). Each turn carries lightweight viewport context (`active_route`, `active_topic_id`, `active_artifact_id`).
2. **Research via existing agents:** the orchestrator runs `web_search_agent`, `github_agent`, `services_agent`, or `vision_agent` as needed so code generation works from real researched facts rather than invented placeholder data.
3. **Generate via `coding_agent`:** on the next orchestrator decision, `coding_agent` runs with `PLAYGROUND_PROMPT`'s runtime constraints plus the gathered evidence (and the active artifact's latest version when iterating):
   - Streams code live to the main stage over the existing job SSE stream (`artifact_start` / `artifact_delta` / `artifact_done`).
   - Emits a `ui_action` SSE event (`open_artifact`) so the split-pane stage opens automatically alongside the chat widget.
   - Saves a versioned row in Postgres and returns short `Findings` (*"Saved `art_42` v1: VRAM Calculator (jsx)"*) so the chat bubble stays concise instead of dumping hundreds of lines of code into scrollback.
4. **Render, inspect, and iterate:**
   - **Renderable kinds** (`jsx`, `html`, `svg`, `markdown`) default to the live **Preview** tab using v2's offline `previewFrame.ts` compiler, local runtime, and CSP, with a **Code** tab toggle.
   - **Code-only kinds** (`python`, `yaml`, `bash`, `sql`, `dockerfile`, etc.) default to the **Code** tab with syntax highlighting, copy/download, and version diffs.
   - **Fix error** and follow-up edits in chat (*"make the slider go up to 48 GB"*) feed the current artifact (and any compile/runtime error) back to `coding_agent` to save the next version (`v2`, `v3`, …).

### 13.2 Persistence & context hygiene (`artifacts` table)

Generated code lives in its own Postgres `artifacts` table rather than inside `messages.content`:

| Column (sketch) | Role |
|---|---|
| `id`, `user_id` | Owner-scoped UUID (`404` for missing or unowned) |
| `conversation_id`, `message_id`, `topic_id` (nullable) | Provenance back to the turn and optional Living Topic ([Pages](Pages.md) §4) |
| `parent_id` (nullable self-FK), `version` | Version chain for iterative edits and **Fix error** repairs |
| `title`, `kind` | Display title and fence/renderer kind (`jsx \| html \| svg \| markdown \| code` + language) |
| `code` | Full self-contained source text |
| `created_at` | Creation timestamp |

- **Context-window protection:** keeping code out of `messages.content` preserves the 16k–32k local context window and KV-cache reuse. Older turns carry only a compact reference (`[artifact art_42: "VRAM Calculator" (jsx, v2)]`), following [Image Chat](Image%20Chat.md)'s reference pattern; full source is injected only when `coding_agent` is actively editing or fixing that artifact.
- **Topic integration:** a Living Topic's `topic_items` (`view_kind = "artifact"`) stores `{ "artifact_id": "…" }` in `payload` instead of duplicating code, so saved artifacts can be pinned onto a Working Table and reopened directly.

### 13.3 Scope boundary

v2.5 and v3's `coding_agent` operate on a **virtual multi-file frontend workspace** rendered in Playground's offline browser sandbox (`connect-src 'none'`). A full-stack repository coding agent (containerized shell execution, arbitrary `npm` packages, git branches/PRs, e.g. via a locked-down Qwen Code sidecar) is a separate, later scope.

## 14. Open questions

- **More libraries?** `d3`, `three` and `framer-motion` are the usual next candidates. See §11 for the checklist and `three` notes.
- **`lucide-react` size.** If the full bundle is too heavy, rewrite `import { X } from "lucide-react"` to per-icon files.
- **HTML and CDNs.** If useful HTML pages keep wanting Chart.js and the like, either offer the local runtime to HTML too or loosen `script-src` for HTML only.
- **Auto-fix vs. manual Fix error.** Settled for build errors in v2.5: the harness repairs them automatically, up to 2 times. Still open for runtime errors from the iframe: one automatic pass, or keep waiting for **Fix error**? Depends on §12.5 item 3 (source maps) first.
- **Standalone `/playground` after v3.** Keep `/playground` as a fast zero-orchestrator scratchpad, or have it save into `artifacts` too (opt-in "Save" button)?

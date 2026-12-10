# Playground

Dec 9, 2026 · @Matthew Herradura

Status: v1 (PR #7) and **v2: offline previews** (§3–§10) built. `/playground` is linked from the sidebar and compiles React previews in the page against a local runtime bundled from `node_modules`. Open questions are in §11.
Related: [Frontend Architecture](Frontend%20Architecture.md), [Paper and Key](Paper%20and%20Key.md)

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

**Sizes:** ~2.1 MB for the whole runtime, most of it `lucide-react` (every icon) and `recharts`. It's local and cached after the first preview. If `lucide-react` turns out to be too big, ship it per-icon instead (§11).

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
| `frontend/app/Sidebar.tsx` | Link to `/playground` |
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

## 11. Open questions

- **More libraries?** `d3`, `three` and `framer-motion` are the usual next candidates. Each adds size, and each is one line in the build script plus one in the prompt.
- **`lucide-react` size.** If the full bundle is too heavy, rewrite `import { X } from "lucide-react"` to per-icon files.
- **HTML and CDNs.** If useful HTML pages keep wanting Chart.js and the like, either offer the local runtime to HTML too or loosen `script-src` for HTML only.
- **Bringing this to chat.** Everything here (`compile()`, the runtime, the CSP) is what an artifact panel in the main chat would reuse.

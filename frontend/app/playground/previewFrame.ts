// The preview iframe's document, from what the server built and ran.
// docs/specs/Playground.md.
//
// Nothing is compiled in the browser: the backend pipeline builds the files with
// esbuild and runs the bundle in headless Chromium before it reaches here, and
// this page renders exactly that bundle with the same document builder
// (lib/playground/document.mjs).
//
// The iframe is sandboxed with allow-scripts and without allow-same-origin
// (PlaygroundView.tsx), so the generated code runs in an opaque origin: it can't
// reach Virgil's cookies, storage, API or DOM. Its CSP lets it load scripts only
// from Virgil and connect nowhere. It talks to the page only by postMessage, and
// the page only listens for errors from that frame.

import { buildDocument } from "@/lib/playground/document.mjs";

export type Kind = "html" | "react" | "svg" | "markdown" | "code";

// A frame's document, or why there isn't one.
export type Prepared = { doc: string; kind: Kind; entry: string } | { error: string; kind?: Kind; entry?: string };

// Which file the workspace renders from, by the same rules as the build check
// (scripts/check-playground-build.mjs).
export function detectWorkspaceEntry(files: Record<string, string>): { kind: Kind; entry: string | null } {
  const names = Object.keys(files);
  if (names.length === 0) return { kind: "code", entry: null };
  for (const candidate of ["App.tsx", "App.jsx", "src/App.tsx", "src/App.jsx", "App.ts", "App.js"]) {
    if (candidate in files) return { kind: "react", entry: candidate };
  }
  for (const candidate of ["index.html", "app.html"]) {
    if (candidate in files) return { kind: "html", entry: candidate };
  }
  const html = names.find((n) => /\.(html|htm)$/i.test(n));
  if (html) return { kind: "html", entry: html };
  const svg = names.find((n) => /\.svg$/i.test(n));
  if (svg) return { kind: "svg", entry: svg };
  const md = names.find((n) => /\.(md|markdown)$/i.test(n));
  if (md) return { kind: "markdown", entry: md };
  const react = names.find((n) => /\.(tsx|jsx)$/i.test(n));
  if (react) return { kind: "react", entry: react };
  return { kind: "code", entry: names[0] };
}

// The document for the workspace as the server last checked it. React needs the
// server's bundle (null when the last build or run failed); HTML and SVG render
// from their file.
export function preparePreview(
  files: Record<string, string>,
  bundle: string | null,
  origin: string,
): Prepared {
  const { kind, entry } = detectWorkspaceEntry(files);
  if (!entry) return { error: "Workspace has no files." };
  if (kind === "react") {
    if (!bundle) return { error: "This version didn't build and run cleanly, so there's no preview.", kind, entry };
    return { doc: buildDocument({ kind: "react", bundle }, origin), kind, entry };
  }
  if (kind === "html") return { doc: buildDocument({ kind: "html", html: files[entry] }, origin), kind, entry };
  if (kind === "svg") return { doc: buildDocument({ kind: "svg", svg: files[entry] }, origin), kind, entry };
  return { error: "Nothing to render in a frame.", kind, entry };
}

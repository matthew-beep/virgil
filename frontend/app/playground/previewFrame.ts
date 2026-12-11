// What the playground got back, and the iframe document that shows it.
// docs/specs/Playground.md.
//
// The iframe is sandboxed with allow-scripts and without allow-same-origin
// (PlaygroundView.tsx), so the generated code runs in an opaque origin: it can't
// reach Virgil's cookies, storage, API or DOM. Its CSP (below) lets it load
// scripts only from Virgil and connect nowhere. It talks to the page only by
// postMessage, and the page only listens for errors from that frame.

export type Kind = "html" | "react" | "svg" | "markdown" | "code";

export type Extracted = {
  kind: Kind;
  lang: string; // the fence tag as written ("" if none)
  code: string;
  closed: boolean; // the closing fence has arrived (or there was no fence)
};

// What generated React code may import, and the file under /playground-runtime/
// that serves each. Built by scripts/build-playground-runtime.mjs; the model is
// told the same list by PLAYGROUND_LIBRARIES in backend/app/api/playground.py.
const LIBRARIES: Record<string, string> = {
  react: "react.js",
  "react/jsx-runtime": "jsx-runtime.js",
  "react-dom": "react-dom.js",
  "react-dom/client": "react-dom-client.js",
  "lucide-react": "lucide-react.js",
  recharts: "recharts.js",
};
const OFFERED = "react, lucide-react, recharts";

// The first fenced block in the reply, or the whole reply if it has none.
export function extract(text: string): Extracted | null {
  const open = /^[ \t]*(`{3,}|~{3,})[ \t]*([\w+#.-]*)[^\n]*\n/m.exec(text);
  if (!open) {
    const code = text.trim();
    return code ? { kind: detect("", code), lang: "", code, closed: true } : null;
  }
  const start = open.index + open[0].length;
  const fence = open[1];
  const close = new RegExp(`^[ \\t]*${fence[0]}{${fence.length},}[ \\t]*$`, "m").exec(text.slice(start));
  const code = close ? text.slice(start, start + close.index).replace(/\n$/, "") : text.slice(start);
  const lang = open[2].toLowerCase();
  return { kind: detect(lang, code), lang, code, closed: !!close };
}

function detect(lang: string, code: string): Kind {
  if (lang === "html" || lang === "htm") return "html";
  if (lang === "svg") return "svg";
  if (lang === "md" || lang === "markdown") return "markdown";
  if (["jsx", "tsx", "react"].includes(lang)) return "react";
  const head = code.trimStart().slice(0, 200).toLowerCase();
  if (["js", "javascript", "ts", "typescript", ""].includes(lang)) {
    if (/export\s+default|from\s+['"]react['"]/.test(code)) return "react";
  }
  if (lang === "xml" || lang === "") {
    if (head.startsWith("<svg") || (head.startsWith("<?xml") && head.includes("<svg"))) return "svg";
  }
  if (lang === "") {
    if (head.startsWith("<!doctype") || head.startsWith("<html")) return "html";
    if (/^#{1,6}\s/.test(head)) return "markdown";
  }
  return "code";
}

// A frame's document, or why there isn't one (a compile or import error).
export type Prepared = { doc: string; kind: Kind; entry: string; bundleMs?: number } | { error: string; kind?: Kind; entry?: string };

function normalizePath(p: string): string {
  return p.replace(/\\/g, "/").replace(/^\.\//, "").replace(/^\/+/, "");
}

function joinVirtualPath(fromFile: string, rel: string): string | null {
  const baseParts = normalizePath(fromFile).split("/").slice(0, -1);
  for (const part of rel.split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") {
      if (baseParts.length === 0) return null;
      baseParts.pop();
    } else {
      baseParts.push(part);
    }
  }
  return baseParts.join("/");
}

function resolveVirtualImport(files: Record<string, string>, fromFile: string, spec: string): string | null {
  const joined = joinVirtualPath(fromFile, spec);
  if (!joined) return null;
  const candidates = [
    joined,
    `${joined}.tsx`,
    `${joined}.ts`,
    `${joined}.jsx`,
    `${joined}.js`,
    `${joined}/index.tsx`,
    `${joined}/index.ts`,
    `${joined}/index.jsx`,
    `${joined}/index.js`,
  ];
  for (const c of candidates) {
    if (c in files) return c;
  }
  return null;
}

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

// Compile and bundle a virtual multi-file workspace (`Record<string, string>`)
// into a single offline, CSP-locked iframe document.
// When `prebuiltBundle` is supplied by the backend's esbuild `check_build`, we
// apply the lucide-react Proxy rewrite and render it via the single-module
// static-importmap `reactDocument` (avoiding dynamic importmaps / multi-blob fetches).
export async function prepareWorkspace(
  rawFiles: Record<string, string>,
  origin: string,
  prebuiltBundle?: string | null,
): Promise<Prepared> {
  const t0 = performance.now();
  const files: Record<string, string> = {};
  for (const [k, v] of Object.entries(rawFiles)) files[normalizePath(k)] = v;

  const { kind, entry } = detectWorkspaceEntry(files);
  if (!entry) return { error: "Workspace has no files." };

  if (kind === "html") {
    return { doc: withHead(files[entry], head(origin)), kind, entry, bundleMs: Math.round(performance.now() - t0) };
  }
  if (kind === "svg") {
    return {
      doc: `<!DOCTYPE html><html><head>${head(origin)}<style>html,body{margin:0;height:100%}body{display:grid;place-items:center;background:#fff}svg{max-width:100%;max-height:100%}</style></head><body>${files[entry]}</body></html>`,
      kind,
      entry,
      bundleMs: Math.round(performance.now() - t0),
    };
  }
  if (kind === "markdown") {
    return { error: "Markdown renders directly without a frame.", kind, entry };
  }
  if (kind !== "react") {
    return { error: "Nothing to render in a frame.", kind, entry };
  }

  if (prebuiltBundle) {
    const rewritten = await rewriteBundledImports(prebuiltBundle);
    if ("error" in rewritten) return { error: rewritten.error, kind, entry };
    return {
      doc: reactInlineDocument(rewritten.js, origin),
      kind,
      entry,
      bundleMs: Math.round(performance.now() - t0),
    };
  }

  const compiled = await compileWorkspace(files);
  if ("error" in compiled) return { error: compiled.error, kind, entry };
  const moduleNames = Object.keys(compiled.modules);
  if (moduleNames.length === 1 && moduleNames[0] === entry) {
    return {
      doc: reactDocument(compiled.modules[entry], origin),
      kind,
      entry,
      bundleMs: Math.round(performance.now() - t0),
    };
  }
  return {
    doc: reactWorkspaceDocument(compiled.modules, entry, origin),
    kind,
    entry,
    bundleMs: Math.round(performance.now() - t0),
  };
}

// Rewrite lucide-react imports in an already-bundled ESM module (from esbuild)
// so missing/renamed/typo'd icon names go through lucide-runtime.mjs's Proxy.
async function rewriteBundledImports(code: string): Promise<{ js: string } | { error: string }> {
  const lexer = await import("es-module-lexer");
  await lexer.init();
  let imports;
  try {
    [imports] = lexer.parse(code);
  } catch (err) {
    return { error: `Doesn't compile: ${err instanceof Error ? err.message : String(err)}` };
  }
  const edits: [number, number, string][] = [];
  let lucideIdx = 0;
  for (const imp of imports) {
    const spec = imp.specifier;
    if (imp.type === "import-meta" || spec == null) continue;
    if (spec === "lucide-react" || (spec.startsWith("lucide-react/icons/") && imp.type !== "dynamic")) {
      if (imp.type !== "dynamic") {
        const rewritten = rewriteLucideImport(code.slice(imp.importStart, imp.importEnd), spec, lucideIdx++);
        if (rewritten != null) {
          edits.push([imp.importStart, imp.importEnd, rewritten]);
          continue;
        }
      }
      if (spec === "lucide-react") continue;
    }
    if (spec in LIBRARIES) continue;
    if (/\.css(\?.*)?$/.test(spec)) {
      if (imp.type !== "dynamic") edits.push([imp.importStart, imp.importEnd, ""]);
      continue;
    }
    return { error: `Imports "${spec}", which isn't available. Available: ${OFFERED}.` };
  }
  let js = code;
  for (const [s, e, rep] of edits.sort((a, b) => b[0] - a[0])) {
    js = js.slice(0, s) + rep + js.slice(e).replace(/^;/, "");
  }
  return { js };
}

// `origin` is Virgil's (window.location.origin): where the runtime is served from.
export async function prepare(kind: Kind, code: string, origin: string): Promise<Prepared> {
  if (kind === "html") return { doc: withHead(code, head(origin)), kind, entry: "index.html" };
  if (kind === "svg") {
    return {
      doc: `<!DOCTYPE html><html><head>${head(origin)}<style>html,body{margin:0;height:100%}body{display:grid;place-items:center;background:#fff}svg{max-width:100%;max-height:100%}</style></head><body>${code}</body></html>`,
      kind,
      entry: "graphic.svg",
    };
  }
  if (kind === "react") {
    const compiled = await compile(code);
    return "error" in compiled ? compiled : { doc: reactDocument(compiled.js, origin), kind, entry: "App.tsx" };
  }
  return { error: "Nothing to render in a frame." };
}

export async function compileWorkspace(
  files: Record<string, string>,
): Promise<{ modules: Record<string, string> } | { error: string }> {
  const [{ transform }, lexer] = await Promise.all([import("sucrase"), import("es-module-lexer")]);
  await lexer.init();
  const modules: Record<string, string> = {};

  for (const [path, source] of Object.entries(files)) {
    if (!/\.(tsx|ts|jsx|js|mjs)$/i.test(path)) continue;
    let js: string;
    try {
      js = transform(source, {
        transforms: ["typescript", "jsx"],
        jsxRuntime: "automatic",
        production: true,
        filePath: path,
      }).code;
    } catch (err) {
      return { error: `Doesn't compile (${path}): ${err instanceof Error ? err.message : String(err)}` };
    }

    let imports;
    try {
      [imports] = lexer.parse(js);
    } catch (err) {
      return { error: `Doesn't compile (${path}): ${err instanceof Error ? err.message : String(err)}` };
    }

    const edits: [number, number, string][] = [];
    let lucideIdx = 0;
    for (const imp of imports) {
      const spec = imp.specifier;
      if (imp.type === "import-meta" || spec == null) continue;
      if (spec === "lucide-react" || (spec.startsWith("lucide-react/icons/") && imp.type !== "dynamic")) {
        if (imp.type !== "dynamic") {
          const rewritten = rewriteLucideImport(js.slice(imp.importStart, imp.importEnd), spec, lucideIdx++);
          if (rewritten != null) {
            edits.push([imp.importStart, imp.importEnd, rewritten]);
            continue;
          }
        }
        if (spec === "lucide-react") continue;
      }
      if (spec in LIBRARIES) continue;
      if (/\.css(\?.*)?$/.test(spec)) {
        if (imp.type !== "dynamic") edits.push([imp.importStart, imp.importEnd, ""]);
        continue;
      }
      if (spec.startsWith("./") || spec.startsWith("../")) {
        const resolved = resolveVirtualImport(files, path, spec);
        if (!resolved) {
          return { error: `${path} imports "${spec}", which doesn't exist in the workspace.` };
        }
        // Rewrite specifier to canonical virtual importmap key.
        const rep = imp.type === "dynamic" ? JSON.stringify(`__vfs__/${resolved}`) : `__vfs__/${resolved}`;
        edits.push([imp.start, imp.end, rep]);
        continue;
      }
      if (spec.startsWith("/")) return { error: `${path} imports "${spec}": use relative paths like "./data".` };
      if (/^[a-z]+:/i.test(spec)) return { error: `${path} imports "${spec}": URLs can't be loaded here.` };
      return { error: `${path} imports "${spec}", which isn't available. Available: ${OFFERED}.` };
    }

    for (const [s, e, rep] of edits.sort((a, b) => b[0] - a[0])) {
      js = js.slice(0, s) + rep + (rep === "" ? js.slice(e).replace(/^;/, "") : js.slice(e));
    }
    modules[path] = js;
  }

  return { modules };
}

// JSX/TSX to plain ESM (sucrase), then every import checked against LIBRARIES
// by position (es-module-lexer), not by pattern: comments and strings that look
// like imports are left alone. Loaded on first use; only this page needs them.
export async function compile(code: string): Promise<{ js: string } | { error: string }> {
  const [{ transform }, lexer] = await Promise.all([import("sucrase"), import("es-module-lexer")]);
  let js: string;
  try {
    js = transform(code, {
      transforms: ["typescript", "jsx"],
      jsxRuntime: "automatic",
      production: true,
      filePath: "App.tsx",
    }).code;
  } catch (err) {
    return { error: `Doesn't compile: ${err instanceof Error ? err.message : String(err)}` };
  }

  await lexer.init();
  let imports;
  try {
    [imports] = lexer.parse(js);
  } catch (err) {
    return { error: `Doesn't compile: ${err instanceof Error ? err.message : String(err)}` };
  }
  // Rewrites applied from the end so earlier positions stay right:
  // - CSS imports are removed (Tailwind does the styling).
  // - Static lucide-react imports go through its default Proxy so missing/v0/typo
  //   icon names resolve instead of failing ESM linking.
  const edits: [number, number, string][] = [];
  let lucideIdx = 0;
  for (const imp of imports) {
    const spec = imp.specifier;
    // import.meta, or import() of a computed string: nothing to check.
    if (imp.type === "import-meta" || spec == null) continue;
    if (spec === "lucide-react" || (spec.startsWith("lucide-react/icons/") && imp.type !== "dynamic")) {
      if (imp.type !== "dynamic") {
        const rewritten = rewriteLucideImport(js.slice(imp.importStart, imp.importEnd), spec, lucideIdx++);
        if (rewritten != null) {
          edits.push([imp.importStart, imp.importEnd, rewritten]);
          continue;
        }
      }
      if (spec === "lucide-react") continue;
    }
    if (spec in LIBRARIES) continue;
    if (/\.css(\?.*)?$/.test(spec)) {
      if (imp.type !== "dynamic") edits.push([imp.importStart, imp.importEnd, ""]);
      continue;
    }
    if (/^(\.|\/)/.test(spec)) return { error: `Imports "${spec}": only one file is supported.` };
    if (/^[a-z]+:/i.test(spec)) return { error: `Imports "${spec}": URLs can't be loaded here.` };
    return { error: `Imports "${spec}", which isn't available. Available: ${OFFERED}.` };
  }
  for (const [s, e, rep] of edits.sort((a, b) => b[0] - a[0])) js = js.slice(0, s) + rep + js.slice(e).replace(/^;/, "");
  return { js };
}

// Rewrite static lucide-react imports to read from its default Proxy so one
// missing icon name (e.g. removed v0 brand icons or typos) never breaks the preview.
function rewriteLucideImport(stmt: string, spec: string, idx: number): string | null {
  if (!/^import\b/.test(stmt)) return null;
  const fromMatch = /\bfrom\s*(?:"[^"]*"|'[^']*')\s*$/.exec(stmt);
  if (!fromMatch) return null; // side-effect `import "lucide-react"`
  const clause = stmt
    .slice("import".length, fromMatch.index)
    .replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, " ")
    .trim();
  if (!clause) return null;

  const id = `__lucide_${idx}`;
  const base = `import ${id} from "lucide-react";`;

  if (spec.startsWith("lucide-react/icons/")) {
    const iconName = spec
      .slice("lucide-react/icons/".length)
      .replace(/\.(m?js|tsx?)$/, "")
      .split(/[-_]+/)
      .filter(Boolean)
      .map((p) => p[0].toUpperCase() + p.slice(1))
      .join("");
    if (/^[A-Za-z_$][\w$]*$/.test(clause) && iconName) {
      return `${base} const ${clause} = ${id}[${JSON.stringify(iconName)}];`;
    }
    return null;
  }

  const nsMatch = /^\*\s*as\s+([A-Za-z_$][\w$]*)$/.exec(clause);
  if (nsMatch) return `import ${nsMatch[1]} from "lucide-react";`;

  let rest = clause;
  const decls: string[] = [];
  const braceStart = rest.indexOf("{");
  const starStart = rest.indexOf("*");
  const splitAt = braceStart >= 0 ? braceStart : starStart;

  if (splitAt > 0) {
    const defName = rest.slice(0, splitAt).replace(/,\s*$/, "").trim();
    if (/^[A-Za-z_$][\w$]*$/.test(defName)) decls.push(`const ${defName} = ${id};`);
    rest = rest.slice(splitAt).trim();
  } else if (splitAt < 0) {
    if (/^[A-Za-z_$][\w$]*$/.test(rest)) return `import ${rest} from "lucide-react";`;
    return null;
  }

  if (rest.startsWith("*")) {
    const m = /^\*\s*as\s+([A-Za-z_$][\w$]*)$/.exec(rest);
    if (!m) return null;
    decls.push(`const ${m[1]} = ${id};`);
    return `${base} ${decls.join(" ")}`;
  }

  if (rest.startsWith("{") && rest.endsWith("}")) {
    const inner = rest.slice(1, -1).trim();
    const bindings: string[] = [];
    for (const part of inner.split(",")) {
      const item = part.trim();
      if (!item) continue;
      const m = /^([A-Za-z_$][\w$]*|"[^"]*"|'[^']*')(?:\s+as\s+([A-Za-z_$][\w$]*))?$/.exec(item);
      if (!m) return null;
      if (m[1] === "default" && m[2]) decls.push(`const ${m[2]} = ${id};`);
      else bindings.push(m[2] ? `${m[1]}: ${m[2]}` : m[1]);
    }
    if (bindings.length > 0) decls.push(`const { ${bindings.join(", ")} } = ${id};`);
    return decls.length > 0 ? `${base} ${decls.join(" ")}` : base;
  }

  return null;
}

// First thing in every frame's <head>: the CSP, then the error reporter.
// - script-src: Virgil's runtime, inline scripts (generated HTML, the React
//   bootstrap, the import map) and blob: (the compiled component).
// - connect-src 'none', images and fonts from data:/blob: only, forms nowhere:
//   generated code can't send anything anywhere.
function head(origin: string): string {
  const csp = [
    "default-src 'none'",
    `script-src ${origin} 'unsafe-inline' blob:`,
    `style-src ${origin} 'unsafe-inline'`,
    "img-src data: blob:",
    "font-src data:",
    "media-src data: blob:",
    "connect-src 'none'",
    "form-action 'none'",
    "base-uri 'none'",
  ].join("; ");
  return `<meta http-equiv="Content-Security-Policy" content="${csp}">
<script>
(function () {
  function send(message) { parent.postMessage({ type: "playground-error", message: String(message) }, "*"); }
  window.__report = send;
  window.addEventListener("error", function (e) { send(e.error && e.error.message ? e.error.message : e.message); });
  window.addEventListener("unhandledrejection", function (e) { send(e.reason && e.reason.message ? e.reason.message : e.reason); });
  // Blocked by the CSP: say what, so it doesn't fail silently.
  document.addEventListener("securitypolicyviolation", function (e) {
    send("Blocked " + e.effectiveDirective.replace(/-src(-elem|-attr)?$/, "") + ": " + (e.blockedURI || "inline"));
  });
})();
</script>`;
}

// Right after <head> if it has one, so a leading <!DOCTYPE> stays first.
function withHead(html: string, inject: string): string {
  const tag = /<head[^>]*>/i.exec(html);
  if (tag) return html.slice(0, tag.index + tag[0].length) + inject + html.slice(tag.index + tag[0].length);
  const doctype = /^\s*<!doctype[^>]*>/i.exec(html);
  if (doctype) return doctype[0] + "<head>" + inject + "</head>" + html.slice(doctype[0].length);
  return "<head>" + inject + "</head>" + html;
}

// React pre-bundled workspace (from esbuild): runs directly as an inline
// <script type="module"> with zero blob: URLs, so opaque-origin sandboxes
// (without allow-same-origin) never hit `Failed to fetch dynamically imported module: blob:null/...`.
function reactInlineDocument(js: string, origin: string): string {
  const base = `${origin}/playground-assets/`;
  const imports = Object.fromEntries(Object.entries(LIBRARIES).map(([spec, file]) => [spec, base + file]));
  // Prevent any `</script>` inside user strings from closing the module tag.
  const safeJs = js.replace(/<\/(script)/gi, "<\\/$1");
  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
${head(origin)}
<script type="importmap">${JSON.stringify({ imports })}</script>
<script src="${base}tailwind.js"></script>
<style>html,body{margin:0}body{font-family:system-ui,sans-serif}</style>
</head>
<body>
<div id="root"></div>
<script type="module" onerror="window.__report('Preview module failed to load (import or syntax error — check DevTools console).')">
${safeJs}
</script>
<script>
setTimeout(function () {
  if (!window.__virgilMounted && !document.getElementById("root").firstChild) {
    window.__report("Preview did not mount (module failed to link or threw before render — check DevTools console).");
  }
}, 1500);
</script>
</body>
</html>`;
}

// React multi-file workspace: creates a blob URL for each compiled virtual module
// synchronously in <head>, registers them alongside /playground-runtime/ in a
// dynamic importmap before the module bootstrap runs, and mounts `entry`.
function reactWorkspaceDocument(modules: Record<string, string>, entry: string, origin: string): string {
  const base = `${origin}/playground-assets/`;
  const baseImports = Object.fromEntries(Object.entries(LIBRARIES).map(([spec, file]) => [spec, base + file]));
  const safeModules = JSON.stringify(modules).replace(/</g, "\\u003c");
  const safeBase = JSON.stringify(baseImports).replace(/</g, "\\u003c");
  const entrySpec = JSON.stringify(`__vfs__/${entry}`);
  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
${head(origin)}
<script>
(function () {
  var modules = ${safeModules};
  var imports = ${safeBase};
  for (var path in modules) {
    if (Object.prototype.hasOwnProperty.call(modules, path)) {
      imports["__vfs__/" + path] = URL.createObjectURL(new Blob([modules[path]], { type: "text/javascript" }));
    }
  }
  var im = document.createElement("script");
  im.type = "importmap";
  im.textContent = JSON.stringify({ imports: imports });
  document.head.appendChild(im);
})();
</script>
<script src="${base}tailwind.js"></script>
<style>html,body{margin:0}body{font-family:system-ui,sans-serif}</style>
</head>
<body>
<div id="root"></div>
<script type="module">
try {
  const mod = await import(${entrySpec});
  const App = mod.default ?? mod.App ?? Object.values(mod).find((v) => typeof v === "function");
  if (!App) throw new Error("No component to render: export default a component.");
  const { createElement } = await import("react");
  const { createRoot } = await import("react-dom/client");
  createRoot(document.getElementById("root"), {
    onUncaughtError: (e) => window.__report(e && e.message ? e.message : e),
  }).render(createElement(App));
} catch (e) {
  window.__report(e && e.message ? e.message : e);
}
</script>
</body>
</html>`;
}

// React: the compiled module is imported from a blob URL; its imports resolve
// through the import map to Virgil's /playground-runtime/.
function reactDocument(js: string, origin: string): string {
  const base = `${origin}/playground-assets/`;
  const imports = Object.fromEntries(Object.entries(LIBRARIES).map(([spec, file]) => [spec, base + file]));
  // JSON in a <script> can't contain "</script>"; < keeps it inert.
  const source = JSON.stringify(js).replace(/</g, "\\u003c");
  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
${head(origin)}
<script type="importmap">${JSON.stringify({ imports })}</script>
<script src="${base}tailwind.js"></script>
<style>html,body{margin:0}body{font-family:system-ui,sans-serif}</style>
</head>
<body>
<div id="root"></div>
<script type="module">
try {
  const url = URL.createObjectURL(new Blob([${source}], { type: "text/javascript" }));
  const mod = await import(url);
  const App = mod.default ?? mod.App ?? Object.values(mod).find((v) => typeof v === "function");
  if (!App) throw new Error("No component to render: export default a component.");
  const { createElement } = await import("react");
  const { createRoot } = await import("react-dom/client");
  createRoot(document.getElementById("root"), {
    onUncaughtError: (e) => window.__report(e && e.message ? e.message : e),
  }).render(createElement(App));
} catch (e) {
  window.__report(e && e.message ? e.message : e);
}
</script>
</body>
</html>`;
}

// What a download is saved as.
export function fileName(kind: Kind, lang: string): string {
  const ext = { html: "html", react: lang === "tsx" ? "tsx" : "jsx", svg: "svg", markdown: "md", code: lang || "txt" }[kind];
  return `playground.${ext}`;
}

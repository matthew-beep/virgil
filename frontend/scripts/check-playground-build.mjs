// Validate a virtual multi-file Playground workspace in memory using esbuild.
// Reads JSON from stdin: { files: Record<string, string>, allowed?: string[] }
// Writes JSON to stdout: { ok: true, kind, entry, files } | { ok: false, errors: [{ file, line, col, message }] }

import * as esbuild from "esbuild";
import { init as lexerInit, parse as lexerParse } from "es-module-lexer";

const DEFAULT_ALLOWED = [
  "react",
  "react-dom",
  "react-dom/client",
  "react/jsx-runtime",
  "lucide-react",
  "recharts",
];

function readStdin() {
  return new Promise((resolve, reject) => {
    let data = "";
    process.stdin.setEncoding("utf8");
    process.stdin.on("data", (chunk) => (data += chunk));
    process.stdin.on("end", () => resolve(data));
    process.stdin.on("error", reject);
  });
}

function normalizePath(p) {
  return p.replace(/\\/g, "/").replace(/^\.\//, "").replace(/^\/+/, "");
}

function joinPath(fromFile, rel) {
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

function resolveVirtual(files, fromFile, spec) {
  const joined = joinPath(fromFile, spec);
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

function loaderFor(path) {
  if (path.endsWith(".tsx")) return "tsx";
  if (path.endsWith(".ts")) return "ts";
  if (path.endsWith(".jsx")) return "jsx";
  if (path.endsWith(".js") || path.endsWith(".mjs")) return "js";
  if (path.endsWith(".json")) return "json";
  return "tsx";
}

function detectEntry(files) {
  const names = Object.keys(files);
  for (const name of ["App.tsx", "App.jsx", "src/App.tsx", "src/App.jsx", "App.ts", "App.js"]) {
    if (name in files) return { kind: "react", entry: name };
  }
  for (const name of ["index.html", "app.html"]) {
    if (name in files) return { kind: "html", entry: name };
  }
  const html = names.find((n) => n.endsWith(".html") || n.endsWith(".htm"));
  if (html) return { kind: "html", entry: html };
  const svg = names.find((n) => n.endsWith(".svg"));
  if (svg) return { kind: "svg", entry: svg };
  const md = names.find((n) => n.endsWith(".md") || n.endsWith(".markdown"));
  if (md) return { kind: "markdown", entry: md };
  const react = names.find((n) => /\.(tsx|jsx)$/.test(n));
  if (react) return { kind: "react", entry: react };
  return { kind: "code", entry: names[0] || null };
}

async function main() {
  const raw = await readStdin();
  const input = JSON.parse(raw || "{}");
  const files = {};
  for (const [k, v] of Object.entries(input.files || {})) {
    files[normalizePath(k)] = String(v);
  }
  const allowed = new Set(input.allowed || DEFAULT_ALLOWED);
  const names = Object.keys(files);

  if (names.length === 0) {
    process.stdout.write(JSON.stringify({ ok: false, errors: [{ file: "", line: 0, col: 0, message: "Workspace has no files." }] }));
    return;
  }

  const { kind, entry } = detectEntry(files);
  if (kind === "html") {
    const html = files[entry];
    const errors = [];
    if (/<script[^>]+src\s*=\s*["']https?:/i.test(html)) {
      errors.push({ file: entry, line: 1, col: 1, message: "External <script src='https://...'> is blocked by CSP. Inline your JS or use React." });
    }
    if (/<link[^>]+href\s*=\s*["']https?:/i.test(html)) {
      errors.push({ file: entry, line: 1, col: 1, message: "External <link href='https://...'> is blocked by CSP. Inline your styles." });
    }
    process.stdout.write(JSON.stringify(errors.length ? { ok: false, errors } : { ok: true, kind, entry, files: names }));
    return;
  }

  if (kind !== "react") {
    process.stdout.write(JSON.stringify({ ok: true, kind, entry, files: names }));
    return;
  }

  const customErrors = [];
  const offered = "react, lucide-react, recharts";

  const virtualPlugin = {
    name: "virgil-vfs",
    setup(build) {
      build.onResolve({ filter: /.*/ }, (args) => {
        if (args.kind === "entry-point" && args.path === "__virgil_mount__.js") {
          return { path: "__virgil_mount__.js", namespace: "virgil-mount" };
        }
        if (args.kind === "entry-point") {
          return { path: normalizePath(args.path), namespace: "vfs" };
        }
        const spec = args.path;
        // Strip CSS imports (Tailwind handles styling).
        if (/\.css(\?.*)?$/.test(spec)) {
          return { path: spec, namespace: "empty-css" };
        }
        if (spec.startsWith("./") || spec.startsWith("../")) {
          const fromFile = args.importer === "__virgil_mount__.js" ? "" : args.importer;
          const resolved = resolveVirtual(files, fromFile, spec);
          if (resolved) return { path: resolved, namespace: "vfs" };
          return {
            errors: [
              {
                text: `Cannot resolve relative import "${spec}" from "${args.importer}". Available files: ${names.join(", ")}.`,
              },
            ],
          };
        }
        if (allowed.has(spec) || spec.startsWith("lucide-react/icons/")) {
          return { path: spec, external: true };
        }
        return {
          errors: [
            {
              text: `Imports "${spec}", which isn't available. Available packages: ${offered}.`,
            },
          ],
        };
      });

      build.onLoad({ filter: /.*/, namespace: "virgil-mount" }, () => ({
        contents: `
import * as __mod from ${JSON.stringify("./" + entry)};
import { createElement as __ce } from "react";
import { createRoot as __cr } from "react-dom/client";
try {
  const __App = __mod.default ?? __mod.App ?? Object.values(__mod).find((v) => typeof v === "function");
  if (!__App) throw new Error("No component to render: export default a component.");
  __cr(document.getElementById("root"), {
    onUncaughtError: (e) => window.__report && window.__report(e && e.message ? e.message : e),
  }).render(__ce(__App));
  window.__virgilMounted = true;
} catch (e) {
  window.__report && window.__report(e && e.message ? e.message : e);
}
`,
        loader: "js",
      }));

      build.onLoad({ filter: /.*/, namespace: "empty-css" }, () => ({
        contents: "",
        loader: "js",
      }));

      build.onLoad({ filter: /.*/, namespace: "vfs" }, (args) => {
        const contents = files[args.path];
        if (contents == null) {
          return { errors: [{ text: `File not found: ${args.path}` }] };
        }
        return { contents, loader: loaderFor(args.path) };
      });
    },
  };

  try {
    const result = await esbuild.build({
      entryPoints: ["__virgil_mount__.js"],
      bundle: true,
      write: false,
      format: "esm",
      jsx: "automatic",
      target: "es2022",
      logLevel: "silent",
      plugins: [virtualPlugin],
    });

    const entrySrc = files[entry] || "";
    if (!/\bexport\s+default\b/.test(entrySrc) && !/\bexport\s+(?:function|const|class)\s+App\b/.test(entrySrc)) {
      customErrors.push({
        file: entry,
        line: 1,
        col: 1,
        message: `${entry} must export a default React component (export default function App()).`,
      });
    }

    if (customErrors.length > 0) {
      process.stdout.write(JSON.stringify({ ok: false, errors: customErrors }));
      return;
    }

    const bundle = await rewriteLucideImports(result.outputFiles?.[0]?.text || "");
    process.stdout.write(
      JSON.stringify({
        ok: true,
        kind,
        entry,
        files: names,
        bundleBytes: result.outputFiles?.[0]?.contents?.length || 0,
        bundle,
      })
    );
  } catch (err) {
    const errs = (err.errors || []).map((e) => ({
      file: e.location?.file ? normalizePath(e.location.file.replace(/^vfs:/, "")) : entry,
      line: e.location?.line || 0,
      col: e.location?.column || 0,
      message: e.text || String(err),
    }));
    if (errs.length === 0) {
      errs.push({ file: entry, line: 0, col: 0, message: err.message || String(err) });
    }
    process.stdout.write(JSON.stringify({ ok: false, errors: errs }));
  }
}

// Static lucide-react imports in the bundle read from its default Proxy
// (scripts/lucide-runtime.mjs), so a missing, renamed or invented icon name
// renders a fallback instead of failing ESM linking.
async function rewriteLucideImports(code) {
  await lexerInit();
  const [imports] = lexerParse(code);
  const edits = [];
  let idx = 0;
  for (const imp of imports) {
    if (imp.specifier !== "lucide-react" || imp.type !== "static") continue;
    const rewritten = rewriteLucideImport(code.slice(imp.importStart, imp.importEnd), idx++);
    if (rewritten != null) edits.push([imp.importStart, imp.importEnd, rewritten]);
  }
  let js = code;
  for (const [s, e, rep] of edits.sort((a, b) => b[0] - a[0])) {
    js = js.slice(0, s) + rep + js.slice(e).replace(/^;/, "");
  }
  return js;
}

// `import { A, B as C } from "lucide-react"` -> `import __lucide_0 from "lucide-react"; const { A, B: C } = __lucide_0;`
// (esbuild's output only uses named and namespace imports.)
function rewriteLucideImport(stmt, idx) {
  const m = /^import\s*([\s\S]*?)\s*from\s*["']lucide-react["']\s*;?$/.exec(stmt.trim());
  if (!m) return null;
  const clause = m[1].trim();
  const id = `__lucide_${idx}`;
  const ns = /^\*\s*as\s+([A-Za-z_$][\w$]*)$/.exec(clause);
  if (ns) return `import ${ns[1]} from "lucide-react";`;
  if (/^[A-Za-z_$][\w$]*$/.test(clause)) return `import ${clause} from "lucide-react";`;
  const named = /^(?:([A-Za-z_$][\w$]*)\s*,\s*)?\{([\s\S]*)\}$/.exec(clause);
  if (!named) return null;
  const decls = [];
  if (named[1]) decls.push(`const ${named[1]} = ${id};`);
  const bindings = [];
  for (const part of named[2].split(",")) {
    const item = part.trim();
    if (!item) continue;
    const b = /^([A-Za-z_$][\w$]*)(?:\s+as\s+([A-Za-z_$][\w$]*))?$/.exec(item);
    if (!b) return null;
    if (b[1] === "default") decls.push(`const ${b[2] || "default_"} = ${id};`);
    else bindings.push(b[2] ? `${b[1]}: ${b[2]}` : b[1]);
  }
  if (bindings.length) decls.push(`const { ${bindings.join(", ")} } = ${id};`);
  return `import ${id} from "lucide-react"; ${decls.join(" ")}`;
}

main().catch((err) => {
  process.stdout.write(JSON.stringify({ ok: false, errors: [{ file: "", line: 0, col: 0, message: String(err) }] }));
  process.exit(0);
});

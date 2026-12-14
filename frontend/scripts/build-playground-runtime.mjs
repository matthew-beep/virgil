// Builds what the playground's preview iframe loads: React, the libraries the
// model may import, and Tailwind, from node_modules into public/playground-runtime/.
// Run by `predev` and `prebuild`, so the files always match package.json.
// docs/specs/Playground.md §4.
//
// The iframe imports these by the import map in lib/playground/document.mjs.
// LIBRARIES there, PLAYGROUND_LIBRARIES in backend/app/agents/playground_pipeline.py and the
// entries here must name the same packages.

import { build } from "esbuild";
import { copyFile, mkdir, rm, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(join(root, "package.json"));
const out = join(root, "public", "playground-runtime");
// Inside the frontend, so the entries resolve packages from its node_modules.
const src = join(root, "node_modules", ".cache", "playground-runtime");

// React is CommonJS: esbuild can't turn `export *` of it into named exports, so
// each entry lists them, read from the module itself.
function commonJsEntry(specifier) {
  const names = Object.keys(require(specifier)).filter((n) => n !== "default" && /^[A-Za-z_$][\w$]*$/.test(n));
  return [
    `import * as m from ${JSON.stringify(specifier)};`,
    `export default m;`,
    `export const { ${names.join(", ")} } = m;`,
  ].join("\n");
}

// Output file (without .js) -> entry source.
const entries = {
  react: commonJsEntry("react"),
  "jsx-runtime": commonJsEntry("react/jsx-runtime"),
  "react-dom": commonJsEntry("react-dom"),
  "react-dom-client": commonJsEntry("react-dom/client"),
  // Wrapped so v0 brand icons, typos, and invented names resolve instead of
  // failing ESM linking (scripts/lucide-runtime.mjs).
  "lucide-react": `export * from ${JSON.stringify(join(root, "scripts", "lucide-runtime.mjs"))};\nexport { default } from ${JSON.stringify(join(root, "scripts", "lucide-runtime.mjs"))};`,
  recharts: `export * from "recharts";`,
};

await rm(src, { recursive: true, force: true });
await mkdir(src, { recursive: true });
for (const [name, code] of Object.entries(entries)) await writeFile(join(src, `${name}.js`), code + "\n");

await rm(out, { recursive: true, force: true });
await build({
  entryPoints: Object.keys(entries).map((name) => join(src, `${name}.js`)),
  outdir: out,
  bundle: true,
  // One shared React chunk: recharts and the generated component use the same copy.
  splitting: true,
  format: "esm",
  minify: true,
  target: "es2022",
  define: { "process.env.NODE_ENV": '"production"' },
  chunkNames: "chunk-[hash]",
  logLevel: "warning",
});

// Tailwind v4's in-browser build: a classic script that styles the page's classes.
await copyFile(require.resolve("@tailwindcss/browser"), join(out, "tailwind.js"));

console.log("playground runtime built");

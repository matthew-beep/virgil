// What the playground got back, and the iframe document that shows it.
//
// The iframe is sandboxed with allow-scripts and without allow-same-origin
// (PlaygroundView.tsx), so the generated code runs in an opaque origin: it can't
// reach Virgil's cookies, storage, API or DOM. It only talks to the page by
// postMessage, and the page only listens for errors from that frame.

export type Kind = "html" | "react" | "svg" | "markdown" | "code";

export type Extracted = {
  kind: Kind;
  lang: string; // the fence tag as written ("" if none)
  code: string;
  closed: boolean; // the closing fence has arrived (or there was no fence)
};

// Pinned so a preview renders the same tomorrow. React matches the app's own.
const REACT = "19.3.0";
const BABEL = "https://unpkg.com/@babel/standalone@7.26.4/babel.min.js";
const TAILWIND = "https://cdn.tailwindcss.com/3.4.16";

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

// Sends uncaught errors to the page; PlaygroundView shows them under the preview.
const REPORTER = `<script>
(function () {
  function send(message) { parent.postMessage({ type: "playground-error", message: String(message) }, "*"); }
  window.__report = send;
  window.addEventListener("error", function (e) { send(e.error && e.error.stack ? e.error.message : e.message); });
  window.addEventListener("unhandledrejection", function (e) { send(e.reason && e.reason.message ? e.reason.message : e.reason); });
})();
</script>`;

// The iframe's srcdoc for a kind that renders in a frame (not markdown or code).
export function frameDocument(kind: Kind, code: string): string {
  if (kind === "html") return withReporter(code);
  if (kind === "svg") {
    return `<!DOCTYPE html><html><head>${REPORTER}<style>html,body{margin:0;height:100%}body{display:grid;place-items:center;background:#fff}svg{max-width:100%;max-height:100%}</style></head><body>${code}</body></html>`;
  }
  return reactDocument(code);
}

// Right after <head> if it has one, so a leading <!DOCTYPE> stays first.
function withReporter(html: string): string {
  const head = /<head[^>]*>/i.exec(html);
  if (head) return html.slice(0, head.index + head[0].length) + REPORTER + html.slice(head.index + head[0].length);
  const doctype = /^\s*<!doctype[^>]*>/i.exec(html);
  if (doctype) return doctype[0] + REPORTER + html.slice(doctype[0].length);
  return REPORTER + html;
}

// React: compile JSX/TSX in the frame with Babel, then import it as a module.
// `react` and `react-dom` come from the import map; any other package the model
// imports is fetched from esm.sh, sharing that one React.
function reactDocument(code: string): string {
  const imports = {
    react: `https://esm.sh/react@${REACT}`,
    "react/jsx-runtime": `https://esm.sh/react@${REACT}/jsx-runtime`,
    "react-dom": `https://esm.sh/react-dom@${REACT}?external=react`,
    "react-dom/client": `https://esm.sh/react-dom@${REACT}/client?external=react`,
  };
  // JSON in a <script> can't contain "</script>"; < keeps it inert.
  const source = JSON.stringify(code).replace(/</g, "\\u003c");
  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
${REPORTER}
<script type="importmap">${JSON.stringify({ imports })}</script>
<script src="${BABEL}"></script>
<script src="${TAILWIND}"></script>
<style>html,body{margin:0}body{font-family:system-ui,sans-serif}</style>
</head>
<body>
<div id="root"></div>
<script type="module">
const source = ${source};
const bare = (s) => !/^(\\.|\\/|https?:|data:|blob:)/.test(s);
const mapped = ${JSON.stringify(Object.keys(imports))};
try {
  let out = Babel.transform(source, {
    filename: "App.tsx",
    sourceType: "module",
    presets: [["typescript", { isTSX: true, allExtensions: true }], ["react", { runtime: "automatic" }]],
  }).code;
  // Bare imports the map doesn't cover go to esm.sh.
  out = out.replace(/(\\bfrom\\s*|\\bimport\\s*\\(?\\s*)(["'])([^"']+)\\2/g, (m, pre, q, spec) =>
    bare(spec) && !mapped.includes(spec) ? pre + q + "https://esm.sh/" + spec + "?external=react,react-dom" + q : m);
  const url = URL.createObjectURL(new Blob([out], { type: "text/javascript" }));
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

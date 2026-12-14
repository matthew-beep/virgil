// The Playground preview's HTML document, built one way for both places that
// load it: the sandboxed iframe (app/playground/previewFrame.ts) and the
// headless run check (scripts/run-playground.mjs). docs/specs/Playground.md.
//
// Plain JS (with JSDoc types) so Node can import it without a build step.

/** What generated React code may import, and the runtime file that serves it.
 * Built by scripts/build-playground-runtime.mjs; the model is told the same list
 * by PLAYGROUND_LIBRARIES in backend/app/agents/playground_pipeline.py. */
export const LIBRARIES = {
  react: "react.js",
  "react/jsx-runtime": "jsx-runtime.js",
  "react-dom": "react-dom.js",
  "react-dom/client": "react-dom-client.js",
  "lucide-react": "lucide-react.js",
  recharts: "recharts.js",
};

/**
 * @typedef {{ kind: "react", bundle: string }
 *   | { kind: "html", html: string }
 *   | { kind: "svg", svg: string }} Previewable
 */

/**
 * The full document for a checked build.
 * `origin` is where /playground-assets/ is served from.
 * @param {Previewable} item
 * @param {string} origin
 * @returns {string}
 */
export function buildDocument(item, origin) {
  if (item.kind === "html") return withHead(item.html, head(origin));
  if (item.kind === "svg") {
    return `<!DOCTYPE html><html><head>${head(origin)}<style>html,body{margin:0;height:100%}body{display:grid;place-items:center;background:#fff}svg{max-width:100%;max-height:100%}</style></head><body>${item.svg}</body></html>`;
  }
  return reactDocument(item.bundle, origin);
}

// First thing in every frame's <head>: the CSP, then the error reporter.
// - script-src: Virgil's runtime and inline scripts (generated HTML, the
//   bundled app, the import map).
// - connect-src 'none', images and fonts from data:/blob: only, forms nowhere:
//   generated code can't send anything anywhere.
// Errors go to the parent page by postMessage (in the headless check the page
// is its own parent and listens for them itself).
function head(origin) {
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
function withHead(html, inject) {
  const tag = /<head[^>]*>/i.exec(html);
  if (tag) return html.slice(0, tag.index + tag[0].length) + inject + html.slice(tag.index + tag[0].length);
  const doctype = /^\s*<!doctype[^>]*>/i.exec(html);
  if (doctype) return doctype[0] + "<head>" + inject + "</head>" + html.slice(doctype[0].length);
  return "<head>" + inject + "</head>" + html;
}

// The esbuild bundle (scripts/check-playground-build.mjs) runs as one inline
// module: no blob: URLs, which an opaque-origin sandbox can't import. Its bare
// imports resolve through the import map to the runtime files.
function reactDocument(js, origin) {
  const base = `${origin}/playground-assets/`;
  const imports = Object.fromEntries(Object.entries(LIBRARIES).map(([spec, file]) => [spec, base + file]));
  // A `</script>` inside a string in the app would close the module tag.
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
<script type="module" onerror="window.__report('Preview module failed to load.')">
${safeJs}
</script>
<script>
setTimeout(function () {
  if (!window.__virgilMounted && !document.getElementById("root").firstChild) {
    window.__report("Preview did not mount (a module failed to load, or the app threw before rendering).");
  }
}, 1500);
</script>
</body>
</html>`;
}

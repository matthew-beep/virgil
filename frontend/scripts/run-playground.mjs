// Load a checked Playground build in headless Chromium and report whether it
// actually runs: the same document, CSP and runtime files the preview iframe
// uses (lib/playground/document.mjs, public/playground-runtime/).
//
// Reads JSON from stdin: { kind: "react", bundle } | { kind: "html", html } | { kind: "svg", svg }
// Writes JSON to stdout: { ok, mounted, errors: string[], warnings: string[], ms }
//
// Called by backend/app/tools/workspace.py after every successful build.

import { readFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";

import { buildDocument } from "../lib/playground/document.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const RUNTIME_DIR = join(root, "public", "playground-runtime");
const ORIGIN = "http://playground.local";
const SAFE_FILE = /^[A-Za-z0-9._-]+\.js$/;

// How long to wait for the app to put something in #root, then how long to keep
// listening after that for errors from effects and timers.
const MOUNT_TIMEOUT_MS = 4000;
const SETTLE_MS = 600;

function readStdin() {
  return new Promise((resolve, reject) => {
    let data = "";
    process.stdin.setEncoding("utf8");
    process.stdin.on("data", (chunk) => (data += chunk));
    process.stdin.on("end", () => resolve(data));
    process.stdin.on("error", reject);
  });
}

async function main() {
  const t0 = Date.now();
  const item = JSON.parse((await readStdin()) || "{}");
  const doc = buildDocument(item, ORIGIN);

  const errors = [];
  const warnings = [];
  let infra = false;
  const addError = (msg) => {
    const text = String(msg).slice(0, 500);
    if (text && !errors.includes(text)) errors.push(text);
  };

  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });

    // Every request is served here: the page itself, and the runtime files.
    // Anything else would be blocked by the CSP in the real iframe; abort it.
    await page.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (url.origin !== ORIGIN) return route.abort();
      if (url.pathname === "/__preview") {
        return route.fulfill({ status: 200, contentType: "text/html; charset=utf-8", body: doc });
      }
      const m = /^\/playground-assets\/(.+)$/.exec(url.pathname);
      if (m && SAFE_FILE.test(m[1])) {
        try {
          const body = await readFile(join(RUNTIME_DIR, m[1]));
          return route.fulfill({ status: 200, contentType: "application/javascript; charset=utf-8", body });
        } catch {
          infra = true;
          addError(`Runtime file missing: ${m[1]} (run the frontend's predev script).`);
        }
      }
      return route.fulfill({ status: 404, body: "Not found" });
    });

    // The document reports errors to its parent; here it is its own parent.
    await page.exposeFunction("__virgilRunError", addError);
    await page.addInitScript(() => {
      window.addEventListener("message", (e) => {
        if (e.data && e.data.type === "playground-error") window.__virgilRunError(e.data.message);
      });
    });
    page.on("pageerror", (err) => addError(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") warnings.push(msg.text().slice(0, 300));
    });

    await page.goto(`${ORIGIN}/__preview`, { waitUntil: "load", timeout: 10000 });

    let mounted = true;
    if (item.kind === "react") {
      // Until something renders, or an error says nothing will.
      mounted = false;
      const deadline = Date.now() + MOUNT_TIMEOUT_MS;
      while (Date.now() < deadline && errors.length === 0) {
        mounted = await page.evaluate(() => !!document.getElementById("root")?.firstChild);
        if (mounted) break;
        await page.waitForTimeout(100);
      }
      if (!mounted && errors.length === 0) {
        addError("The app rendered nothing into the page (App returned null, or never rendered).");
      }
    }
    await page.waitForTimeout(SETTLE_MS);

    write({ ok: mounted && errors.length === 0, infra, mounted, errors, warnings: warnings.slice(0, 5), ms: Date.now() - t0 });
  } finally {
    await browser.close();
  }
}

function write(result) {
  process.stdout.write(JSON.stringify(result));
}

main().catch((err) => {
  write({ ok: false, infra: true, mounted: false, errors: [`Run check failed: ${err && err.message ? err.message : err}`], warnings: [], ms: 0 });
  process.exit(0);
});

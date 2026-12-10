"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { useApi } from "@/hooks/ApiProvider";
import { streamPlayground, type DoneEvent } from "@/lib/api";

import Rise from "../Rise";
import { extract, fileName, prepare, type Kind, type Prepared } from "./previewFrame";
import "./Playground.css";

const KIND_LABEL: Record<Kind, string> = {
  html: "HTML",
  react: "React",
  svg: "SVG",
  markdown: "Markdown",
  code: "Code only",
};

// /playground: ask the model for one file of code and see it rendered. Nothing
// is saved: the backend streams the reply straight from the model
// (backend/app/api/playground.py), and refreshing forgets it.
export default function PlaygroundView() {
  const api = useApi();
  const [prompt, setPrompt] = useState("");
  const [think, setThink] = useState(false);
  const [output, setOutput] = useState("");
  const [thinking, setThinking] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stats, setStats] = useState<DoneEvent | null>(null);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  // What the frame shows. Set when the code block closes (or the reply ends),
  // not on every token, so the frame doesn't reload as it streams.
  const [shown, setShown] = useState<{ kind: Kind; code: string } | null>(null);
  const [frameKey, setFrameKey] = useState(0);
  const [frameErrors, setFrameErrors] = useState<string[]>([]);
  const [copied, setCopied] = useState(false);
  // The frame's document, or the compile/import error that stopped it.
  const [frame, setFrame] = useState<Prepared | null>(null);
  // The run the shown code came from, for Fix error: its prompt and whether it
  // was itself a fix.
  const [lastPrompt, setLastPrompt] = useState("");
  const [wasFix, setWasFix] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const frameRef = useRef<HTMLIFrameElement>(null);

  const got = useMemo(() => extract(output), [output]);

  // Show the block as soon as it's complete, even while the reply runs on.
  useEffect(() => {
    if (got?.closed && (got.code !== shown?.code || got.kind !== shown?.kind)) {
      setShown({ kind: got.kind, code: got.code });
      setFrameErrors([]);
    }
  }, [got, shown]);

  // Errors from the generated code, and only from its frame.
  useEffect(() => {
    function onMessage(e: MessageEvent) {
      if (e.source !== frameRef.current?.contentWindow) return;
      const data = e.data as { type?: string; message?: string };
      if (data?.type === "playground-error" && data.message) {
        setFrameErrors((errs) => (errs.includes(data.message!) ? errs : [...errs, data.message!].slice(-5)));
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  // Stop the model if the page goes away mid-reply.
  useEffect(() => () => abortRef.current?.abort(), []);

  // Build the frame's document when what's shown changes. Compiling is async
  // (sucrase and the lexer load on first use); a newer shown wins.
  useEffect(() => {
    if (!shown || !(shown.kind === "html" || shown.kind === "react" || shown.kind === "svg")) {
      setFrame(null);
      return;
    }
    let current = true;
    prepare(shown.kind, shown.code, window.location.origin).then((p) => current && setFrame(p));
    return () => {
      current = false;
    };
  }, [shown]);

  // `fix`: the code that failed and its error, sent back for a corrected file.
  async function generate(fix?: { code: string; error: string }) {
    const text = fix ? lastPrompt : prompt.trim();
    if (!text || running) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setRunning(true);
    setOutput("");
    setThinking("");
    setError(null);
    setStats(null);
    setShown(null);
    setFrameErrors([]);
    setStartedAt(Date.now());
    setLastPrompt(text);
    setWasFix(!!fix);
    let reply = "";
    try {
      for await (const event of streamPlayground(api, { prompt: text, think, fix }, controller.signal)) {
        if (event.type === "token") {
          reply += event.content;
          setOutput(reply);
        } else if (event.type === "thinking") {
          setThinking((t) => t + event.content);
        } else if (event.type === "done") {
          setStats(event);
        } else if (event.type === "error") {
          setError(event.message);
        }
      }
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
      abortRef.current = null;
      // An unclosed block (stopped, or cut off at the context limit) still shows.
      const last = extract(reply);
      if (last) setShown({ kind: last.kind, code: last.code });
    }
  }

  function stop() {
    abortRef.current?.abort();
  }

  async function copy() {
    if (!got) return;
    await navigator.clipboard.writeText(got.code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1200);
  }

  // A file download, not a new tab: a blob URL opened in a tab would run the
  // code in Virgil's own origin, outside the sandbox.
  function download() {
    if (!got) return;
    const url = URL.createObjectURL(new Blob([got.code], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = fileName(got.kind, got.lang);
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const framed = shown && (shown.kind === "html" || shown.kind === "react" || shown.kind === "svg");
  // What went wrong with the shown code: its compile error, else what the frame reported.
  const problems = frame && "error" in frame ? [frame.error] : frameErrors;
  const canFix = !running && !!shown && problems.length > 0;

  return (
    <div className="stage scrolls playground-page">
      <Rise className="screen-head">
        <div className="screen-head-text">
          <h1 className="screen-title">Playground</h1>
          <span className="meta">Generates one file and renders it. Nothing is saved.</span>
        </div>
      </Rise>

      <Rise className="card playground-ask">
        <textarea
          className="playground-prompt"
          value={prompt}
          placeholder="A pomodoro timer with a circular progress ring…"
          rows={3}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              generate();
            }
          }}
        />
        <div className="playground-controls">
          <label className="playground-think">
            <button
              type="button"
              role="switch"
              aria-checked={think}
              className="switch"
              onClick={() => setThink((t) => !t)}
              disabled={running}
            >
              <span />
            </button>
            Think
          </label>
          <span className="meta playground-hint">⌘↵ to generate</span>
          {running ? (
            <button type="button" className="btn" onClick={stop}>
              Stop
            </button>
          ) : (
            <button type="button" className="btn primary" onClick={() => generate()} disabled={!prompt.trim()}>
              Generate
            </button>
          )}
        </div>
      </Rise>

      {(output || thinking || running || error) && (
        <Rise className="playground-panes">
          <section className="card playground-pane">
            <header className="playground-pane-head">
              <span className="status-line">Output{got?.lang ? ` · ${got.lang}` : ""}</span>
              <span className="playground-actions">
                <button type="button" className="btn" onClick={copy} disabled={!got}>
                  {copied ? "Copied" : "Copy"}
                </button>
                <button type="button" className="btn" onClick={download} disabled={!got}>
                  Download
                </button>
              </span>
            </header>
            {thinking && (
              <details className="thinking playground-thinking" open={running && !output}>
                <summary>Thinking</summary>
                <div>{thinking}</div>
              </details>
            )}
            <pre className="playground-output">
              <code>{output || (running ? "…" : "")}</code>
            </pre>
            <Stats running={running} startedAt={startedAt} stats={stats} chars={output.length} fix={wasFix} />
            {error && <div className="playground-error">{error}</div>}
          </section>

          <section className="card playground-pane">
            <header className="playground-pane-head">
              <span className="status-line">
                Preview{shown ? ` · ${KIND_LABEL[shown.kind]}` : got ? ` · ${KIND_LABEL[got.kind]}` : ""}
                {got && !got.closed && running ? " · writing…" : ""}
              </span>
              <span className="playground-actions">
                <button
                  type="button"
                  className="btn"
                  disabled={!framed}
                  onClick={() => {
                    setFrameErrors([]);
                    setFrameKey((k) => k + 1);
                  }}
                >
                  Re-render
                </button>
              </span>
            </header>
            <div className="playground-preview">
              {!shown ? (
                <div className="playground-empty meta">{running ? "Waiting for the code block to finish…" : "Nothing to show"}</div>
              ) : framed && !frame ? (
                <div className="playground-empty meta">Compiling…</div>
              ) : framed && frame && "error" in frame ? (
                <div className="playground-empty meta">Couldn't build the preview: see the error below.</div>
              ) : framed && frame && "doc" in frame ? (
                <iframe
                  key={frameKey}
                  ref={frameRef}
                  title="Preview"
                  className="playground-frame"
                  sandbox="allow-scripts allow-modals allow-forms"
                  srcDoc={frame.doc}
                />
              ) : shown.kind === "markdown" ? (
                <div className="md playground-md">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{shown.code}</ReactMarkdown>
                </div>
              ) : (
                <div className="playground-empty meta">Not something that renders: see Output.</div>
              )}
            </div>
            {problems.length > 0 && (
              <div className="playground-error">
                <div className="playground-error-text">
                  {problems.map((m) => (
                    <div key={m}>{m}</div>
                  ))}
                </div>
                {canFix && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() => generate({ code: shown!.code, error: problems.join("\n") })}
                  >
                    Fix error
                  </button>
                )}
              </div>
            )}
          </section>
        </Rise>
      )}
    </div>
  );
}

// How the run went: what tells you whether the model is fast and complete enough.
function Stats({
  running,
  startedAt,
  stats,
  chars,
  fix,
}: {
  running: boolean;
  startedAt: number | null;
  stats: DoneEvent | null;
  chars: number;
  fix: boolean;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [running]);
  if (!startedAt) return null;
  const parts: string[] = fix ? ["fix"] : [];
  if (running) parts.push(`${((now - startedAt) / 1000).toFixed(1)}s`);
  if (stats) {
    if (stats.ttft_ms != null) parts.push(`first token ${(stats.ttft_ms / 1000).toFixed(1)}s`);
    if (stats.total_ms != null) parts.push(`total ${(stats.total_ms / 1000).toFixed(1)}s`);
    if (stats.gen_tokens != null) parts.push(`${stats.gen_tokens} tokens`);
    if (stats.gen_per_sec != null) parts.push(`${stats.gen_per_sec.toFixed(1)} tok/s`);
    if (stats.finish_reason) parts.push(stats.finish_reason === "length" ? "CUT OFF (length)" : stats.finish_reason);
  } else {
    parts.push(`${chars.toLocaleString()} chars`);
  }
  return <div className={`status-line playground-stats${stats?.finish_reason === "length" ? " cut" : ""}`}>{parts.join(" · ")}</div>;
}

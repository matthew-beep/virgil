"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { usePlayground } from "@/hooks/usePlayground";

import Rise from "@/components/ui/Rise";
import { detectWorkspaceEntry, prepareWorkspace, type Prepared } from "./previewFrame";
import "./Playground.css";

type ViewMode = "preview" | "code" | "split";

function sortFileNames(names: string[]): string[] {
  const priority = (n: string) => {
    if (n === "App.tsx" || n === "App.jsx" || n === "index.html") return 0;
    if (n.endsWith(".ts") || n.endsWith(".json")) return 1;
    return 2;
  };
  return [...names].sort((a, b) => priority(a) - priority(b) || a.localeCompare(b));
}

function lineCount(text: string): number {
  if (!text) return 0;
  return text.split("\n").length;
}

// /playground: virtual multi-file workspace driven by coding_agent.
// Stateless: `files` lives in React state and is sent back on follow-ups and fixes.
export default function PlaygroundView() {
  const [prompt, setPrompt] = useState("");
  const [think, setThink] = useState(false);
  const [activeFile, setActiveFile] = useState<string>("");
  const [mode, setMode] = useState<ViewMode>("preview");

  const { turns, files, editedLines, running, run, stop, reset } = usePlayground({
    onFileEdited: setActiveFile,
  });

  const [frame, setFrame] = useState<Prepared | null>(null);
  const [frameKey, setFrameKey] = useState(0);
  const [frameErrors, setFrameErrors] = useState<string[]>([]);
  const [copied, setCopied] = useState(false);

  const frameRef = useRef<HTMLIFrameElement>(null);
  const turnsEndRef = useRef<HTMLDivElement>(null);

  const fileNames = useMemo(() => sortFileNames(Object.keys(files)), [files]);
  const hasFiles = fileNames.length > 0;
  const workspaceMeta = useMemo(() => detectWorkspaceEntry(files), [files]);

  // Keep activeFile valid as files appear or get deleted.
  useEffect(() => {
    if (fileNames.length === 0) {
      setActiveFile("");
    } else if (!activeFile || !(activeFile in files)) {
      setActiveFile(fileNames[0]);
    }
  }, [fileNames, activeFile, files]);

  // Listen for runtime errors reported by the sandboxed preview iframe.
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

  // Auto-scroll trace rail when turns or steps arrive.
  useEffect(() => {
    turnsEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  // Rebuild the preview document whenever `files` settles (not while mid-edit).
  useEffect(() => {
    if (!hasFiles || running) return;
    if (workspaceMeta.kind === "markdown" || workspaceMeta.kind === "code") {
      setFrame(null);
      return;
    }
    let current = true;
    setFrameErrors([]);
    prepareWorkspace(files, window.location.origin).then((prepared) => {
      if (current) setFrame(prepared);
    });
    return () => {
      current = false;
    };
  }, [files, hasFiles, running, workspaceMeta.kind]);

  async function runTurn(opts?: { fixError?: string }) {
    const fixError = opts?.fixError;
    const text = prompt.trim();
    if ((!text && !fixError) || running) return;
    if (!fixError) setPrompt("");
    setFrameErrors([]);
    await run({ prompt: text, think, fixError });
  }

  function resetWorkspace() {
    reset();
    setActiveFile("");
    setFrame(null);
    setFrameErrors([]);
    setPrompt("");
  }

  function openFile(path: string) {
    if (!(path in files)) return;
    setActiveFile(path);
    if (mode === "preview") setMode("split");
  }

  async function copyActive() {
    if (!activeFile || !(activeFile in files)) return;
    await navigator.clipboard.writeText(files[activeFile]);
    setCopied(true);
    setTimeout(() => setCopied(false), 1200);
  }

  function downloadActive() {
    if (!activeFile || !(activeFile in files)) return;
    const url = URL.createObjectURL(new Blob([files[activeFile]], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = activeFile.split("/").pop() || "playground.tsx";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const totalTokens = useMemo(
    () => turns.reduce((sum, t) => sum + (t.done?.gen_tokens || 0), 0),
    [turns],
  );
  const totalBytes = useMemo(
    () => Object.values(files).reduce((sum, code) => sum + new Blob([code]).size, 0),
    [files],
  );

  const framed =
    hasFiles && (workspaceMeta.kind === "react" || workspaceMeta.kind === "html" || workspaceMeta.kind === "svg");
  const problems = frame && "error" in frame ? [frame.error] : frameErrors;
  const canFix = !running && hasFiles && problems.length > 0;

  const activeSource = activeFile ? files[activeFile] || "" : "";
  const activeEditedSet = useMemo(() => new Set(editedLines[activeFile] || []), [editedLines, activeFile]);

  return (
    <div className="stage playground-page">
      <Rise className="playground-head">
        <div className="playground-head-left">
          <h1 className="screen-title">Playground</h1>
          <span className="pg-pill virgil">coding_agent</span>
        </div>
        <div className="playground-head-right">
          {hasFiles && (
            <span className="pg-pill">
              <span className="pg-dot agent" />
              {fileNames.length} {fileNames.length === 1 ? "file" : "files"} · {(totalBytes / 1024).toFixed(1)} KB
            </span>
          )}
          <span className="pg-pill">
            <span className="pg-dot done" />
            Offline CSP · react, lucide-react, recharts
          </span>
        </div>
      </Rise>

      <div className="playground-shell">
        {/* Left rail: compact agent step trace + iterative follow-up composer */}
        <section className="card pg-rail">
          <header className="pg-rail-head">
            <span className="pg-rail-title">
              <span className="pg-dot virgil" />
              Agent trace &amp; follow-ups
            </span>
            <button type="button" className="btn ghost" onClick={resetWorkspace} disabled={!turns.length && !hasFiles}>
              New
            </button>
          </header>

          <div className="pg-turns">
            {turns.length === 0 ? (
              <div className="pg-empty-rail">
                <p>Describe a UI to build. The agent splits larger apps into virtual files, checks the build, and applies surgical edits on follow-ups.</p>
                <div className="pg-examples">
                  {[
                    "Build a pomodoro timer with a circular SVG ring and session history",
                    "Build an interactive VRAM calculator comparing Qwen3.6 and Qwen4 on 16 GB",
                  ].map((example) => (
                    <button
                      key={example}
                      type="button"
                      className="pg-example-btn"
                      onClick={() => setPrompt(example)}
                    >
                      {example}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              turns.map((turn, idx) => (
                <div key={turn.id} className="pg-turn">
                  <div className="pg-turn-label">
                    Turn {idx + 1} · {turn.isFix ? "Runtime fix" : idx === 0 ? "Initial build" : "Follow-up edit"}
                  </div>
                  <div className="pg-user-msg">{turn.prompt}</div>
                  <div className="pg-trace">
                    {turn.thinking && (
                      <details className="thinking pg-thinking">
                        <summary>Thinking</summary>
                        <div>{turn.thinking}</div>
                      </details>
                    )}
                    {turn.steps.map((step, sIdx) => {
                      const clickable = step.target in files;
                      const dotClass = !step.ok
                        ? "attention"
                        : step.op === "edit_file"
                          ? "virgil"
                          : step.op === "read_file" || step.op === "list_files"
                            ? "agent"
                            : "done";
                      const rowClass = !step.ok
                        ? "pg-step warn"
                        : step.op === "edit_file"
                          ? "pg-step highlight-fix"
                          : "pg-step";
                      return (
                        <button
                          key={`${turn.id}-${sIdx}`}
                          type="button"
                          className={rowClass}
                          disabled={!clickable}
                          onClick={() => clickable && openFile(step.target)}
                          title={step.error || step.errors?.[0]?.message || step.target}
                        >
                          <span className={`pg-dot ${dotClass}`} />
                          <span className="pg-step-op">{step.op}</span>
                          <span className="pg-step-target">{step.target}</span>
                          {step.meta && (
                            <span
                              className={`pg-step-meta ${
                                !step.ok ? "err" : step.op === "edit_file" ? "blue" : step.op === "check_build" ? "add" : ""
                              }`}
                            >
                              {step.meta}
                            </span>
                          )}
                        </button>
                      );
                    })}
                    {running && idx === turns.length - 1 && (
                      <div className="pg-running-note">Working…</div>
                    )}
                    {turn.summary && <div className="pg-turn-summary-text">{turn.summary}</div>}
                    {turn.error && <div className="pg-turn-error">{turn.error}</div>}
                    {turn.done && (
                      <div className="pg-trace-stats">
                        <strong>{turn.done.steps} steps</strong> · {(turn.done.total_ms / 1000).toFixed(1)}s
                        {turn.done.gen_tokens > 0 ? ` · ${turn.done.gen_tokens.toLocaleString()} tok` : ""}
                        {turn.done.auto_fixes > 0 ? ` · ${turn.done.auto_fixes} auto-fix` : ""}
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}
            <div ref={turnsEndRef} />
          </div>

          <div className="pg-composer">
            <textarea
              className="playground-prompt"
              value={prompt}
              placeholder={
                hasFiles
                  ? `Ask for a change to these ${fileNames.length} files…`
                  : "A pomodoro timer with a circular progress ring…"
              }
              rows={2}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                  e.preventDefault();
                  runTurn();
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
              <span className="meta playground-hint">⌘↵ {hasFiles ? "to edit" : "to build"}</span>
              {running ? (
                <button type="button" className="btn" onClick={stop}>
                  Stop
                </button>
              ) : (
                <button type="button" className="btn primary" onClick={() => runTurn()} disabled={!prompt.trim()}>
                  {hasFiles ? "Send" : "Generate"}
                </button>
              )}
            </div>
          </div>
        </section>

        {/* Main stage: Preview-first with Preview/Code/Split toggle & virtual file tabs */}
        <section className="card pg-stage">
          <header className="pg-stage-bar">
            <div className="pg-segmented" role="tablist" aria-label="View mode">
              {(["preview", "code", "split"] as ViewMode[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  role="tab"
                  aria-selected={mode === m}
                  className={`pg-seg-btn${mode === m ? " active" : ""}`}
                  onClick={() => setMode(m)}
                >
                  {m[0].toUpperCase() + m.slice(1)}
                </button>
              ))}
            </div>

            <div className="pg-file-tabs" role="tablist" aria-label="Workspace files">
              {fileNames.map((name) => {
                const edited = (editedLines[name]?.length || 0) > 0;
                return (
                  <button
                    key={name}
                    type="button"
                    role="tab"
                    aria-selected={activeFile === name}
                    className={`pg-file-tab${activeFile === name ? " active" : ""}`}
                    onClick={() => openFile(name)}
                  >
                    {edited && <span className="pg-dot virgil" />}
                    <span>{name}</span>
                    <span className="pg-lines">{lineCount(files[name])}</span>
                  </button>
                );
              })}
            </div>

            <div className="pg-stage-actions">
              {hasFiles && !running && (
                <span className={`pg-pill ${problems.length === 0 ? "done" : "attention"}`}>
                  <span className={`pg-dot ${problems.length === 0 ? "done" : "attention"}`} />
                  {problems.length === 0 ? "0 errors" : `${problems.length} error${problems.length === 1 ? "" : "s"}`}
                </span>
              )}
              <button
                type="button"
                className="btn ghost"
                disabled={!framed || running}
                onClick={() => {
                  setFrameErrors([]);
                  setFrameKey((k) => k + 1);
                }}
              >
                Re-render
              </button>
              <button type="button" className="btn ghost" disabled={!activeFile} onClick={copyActive}>
                {copied ? "Copied" : "Copy"}
              </button>
              <button type="button" className="btn ghost" disabled={!activeFile} onClick={downloadActive}>
                Download
              </button>
            </div>
          </header>

          <div className="pg-stage-body" data-mode={mode}>
            {/* Preview pane */}
            <div className="pg-preview-pane">
              <div className="playground-preview">
                {!hasFiles ? (
                  <div className="playground-empty meta">
                    {running ? "Agent is writing files…" : "Preview will appear here"}
                  </div>
                ) : running ? (
                  <div className="playground-empty meta">Updating workspace…</div>
                ) : framed && !frame ? (
                  <div className="playground-empty meta">Compiling…</div>
                ) : framed && frame && "error" in frame ? (
                  <div className="playground-empty meta">Couldn&apos;t compile the preview: see the error below.</div>
                ) : framed && frame && "doc" in frame ? (
                  <iframe
                    key={frameKey}
                    ref={frameRef}
                    title="Preview"
                    className="playground-frame"
                    sandbox="allow-scripts allow-modals allow-forms"
                    srcDoc={frame.doc}
                  />
                ) : workspaceMeta.kind === "markdown" && workspaceMeta.entry ? (
                  <div className="md playground-md">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{files[workspaceMeta.entry]}</ReactMarkdown>
                  </div>
                ) : (
                  <div className="playground-empty meta">Not a renderable preview — switch to Code.</div>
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
                    <button type="button" className="btn" onClick={() => runTurn({ fixError: problems.join("\n") })}>
                      Fix error
                    </button>
                  )}
                </div>
              )}
            </div>

            {/* Code pane */}
            <div className="pg-code-pane">
              <div className="pg-code-head">
                <span>{activeFile ? `${activeFile} · ${lineCount(activeSource)} lines` : "No file selected"}</span>
                {activeEditedSet.size > 0 && (
                  <span className="pg-diff-badge">Edited · {activeEditedSet.size} lines</span>
                )}
              </div>
              <div className="pg-code-scroll">
                {activeFile ? (
                  activeSource.split("\n").map((line, i) => {
                    const ln = i + 1;
                    const isAdded = activeEditedSet.has(ln);
                    return (
                      <div key={ln} className={`pg-code-line${isAdded ? " added" : ""}`}>
                        <span className="pg-ln">{ln}</span>
                        <span className="pg-gutter">{isAdded ? "+" : ""}</span>
                        <span className="pg-code-text">{line || " "}</span>
                      </div>
                    );
                  })
                ) : (
                  <div className="playground-empty meta" style={{ padding: "24px" }}>
                    Generated files will appear here.
                  </div>
                )}
              </div>
            </div>
          </div>

          <footer className="pg-stage-foot">
            <span>
              {frame && "doc" in frame
                ? `Bundled ${fileNames.length} virtual file${fileNames.length === 1 ? "" : "s"}${
                    frame.bundleMs != null ? ` in ${frame.bundleMs}ms` : ""
                  } · sandbox="allow-scripts" · connect-src 'none'`
                : "Virtual multi-file workspace · offline CSP iframe"}
            </span>
            <span>{totalTokens > 0 ? `Session: ${totalTokens.toLocaleString()} tok` : ""}</span>
          </footer>
        </section>
      </div>
    </div>
  );
}

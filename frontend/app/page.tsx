"use client";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import HealthStatus from "./HealthStatus";
import Sidebar from "./Sidebar";

// All model traffic goes through the backend; the browser never talks to llama-server.
const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

// One line of the backend's NDJSON stream (see backend/app/events.py).
type StreamEvent =
  | { type: "thinking"; content: string }
  | { type: "token"; content: string }
  | {
      type: "done";
      finish_reason?: string;
      ctx_used?: number;
      ctx_max?: number;
      ttft_ms?: number;
      total_ms: number;
      prompt_tokens?: number;
      prompt_per_sec?: number;
      gen_tokens?: number;
      gen_per_sec?: number;
    }
  | { type: "error"; message: string };

type Stats = {
  ttftMs: number;
  totalMs: number;
  ctxUsed?: number;
  ctxMax?: number;
  promptTokens?: number;
  promptPerSec?: number;
  genTokens?: number;
  genPerSec?: number;
};

type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  thinking?: string;
  stats?: Stats;
  error?: string;
};

export default function Home() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [think, setThink] = useState(false);
  const [loading, setLoading] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const [model, setModel] = useState<string | undefined>();

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Model name for the sidebar. Stays undefined if the backend or llama-server is down.
  useEffect(() => {
    fetch(`${BACKEND_URL}/model`)
      .then((r) => r.json())
      .then((m) => setModel(m.name ?? undefined))
      .catch(() => {});
  }, []);

  function newChat() {
    abortRef.current?.abort();
    setMessages([]);
    setInput("");
  }

  const firstQuestion = messages.find((m) => m.role === "user")?.content;
  const chatTitle = firstQuestion ?? "New chat";

  // Patch the in-progress assistant message (always the last one).
  function updateLast(patch: (m: ChatMessage) => ChatMessage) {
    // Empty after "New chat" aborts a stream mid-flight — drop the late update.
    setMessages((prev) => (prev.length ? [...prev.slice(0, -1), patch(prev[prev.length - 1])] : prev));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (loading) {
      abortRef.current?.abort();
      return;
    }
    const text = input.trim();
    if (!text) return;

    // Only role/content go to the model — thinking and errors stay UI-side.
    const history = [...messages, { role: "user" as const, content: text }]
      .filter((m) => !m.error)
      .map(({ role, content }) => ({ role, content }));

    setMessages((prev) => [...prev, { role: "user", content: text }, { role: "assistant", content: "" }]);
    setInput("");
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const res = await fetch(`${BACKEND_URL}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: history, think }),
        signal: controller.signal,
      });

      if (!res.ok || !res.body) {
        throw new Error(`HTTP ${res.status}: ${await res.text()}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finished = false;

      // NDJSON: one event per line, ending with exactly one `done` or `error`.
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (!line.trim()) continue;
          const event: StreamEvent = JSON.parse(line);

          switch (event.type) {
            case "thinking":
              updateLast((m) => ({ ...m, thinking: (m.thinking ?? "") + event.content }));
              break;
            case "token":
              updateLast((m) => ({ ...m, content: m.content + event.content }));
              break;
            case "done":
              finished = true;
              updateLast((m) => ({
                ...m,
                // "length" = generation ran out of room in the context window, not a natural stop.
                ...(event.finish_reason === "length" && {
                  error: "Cut off: hit the context limit. Start a new chat (refresh).",
                }),
                stats: {
                  ttftMs: event.ttft_ms ?? 0,
                  totalMs: event.total_ms,
                  ctxUsed: event.ctx_used,
                  ctxMax: event.ctx_max,
                  promptTokens: event.prompt_tokens,
                  promptPerSec: event.prompt_per_sec,
                  genTokens: event.gen_tokens,
                  genPerSec: event.gen_per_sec,
                },
              }));
              break;
            case "error":
              finished = true;
              updateLast((m) => ({ ...m, error: event.message }));
              break;
          }
        }
      }

      // The backend always ends with done/error; if not, the connection dropped mid-reply.
      if (!finished) throw new Error("stream ended unexpectedly");
    } catch (err) {
      const aborted = controller.signal.aborted;
      updateLast((m) => ({
        ...m,
        error: aborted ? "Stopped." : `Failed to reach backend: ${(err as Error).message}`,
      }));
    } finally {
      abortRef.current = null;
      setLoading(false);
    }
  }

  return (
    <main>
      <Sidebar chatTitle={chatTitle} model={model} onNewChat={newChat} />
      <section className="card chat">
        <header className="chat-head">
          <span className="chat-title">{chatTitle}</span>
          <HealthStatus />
        </header>
        <div className="messages">
          {messages.length === 0 && <p className="empty">Say something to Virgil.</p>}

          {messages.map((msg, i) =>
            msg.role === "user" ? (
              <div key={i} className="user">
                {msg.content}
              </div>
            ) : (
              <div key={i} className="assistant">
                {msg.thinking && (
                  <details className="thinking" open={loading && i === messages.length - 1 && !msg.content}>
                    <summary>Thinking</summary>
                    <div>{msg.thinking}</div>
                  </details>
                )}
                {msg.content ? (
                  <div className="md">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
                  </div>
                ) : (
                  loading && i === messages.length - 1 && !msg.thinking && <div className="stats">…</div>
                )}
                {msg.error && <div className="error">{msg.error}</div>}
                {msg.stats && <StatsLine stats={msg.stats} />}
              </div>
            )
          )}
          <div ref={bottomRef} />
        </div>

        <form className="composer" onSubmit={handleSubmit}>
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Message…"
            autoFocus
          />
          <label className="toggle">
            <input type="checkbox" checked={think} onChange={(e) => setThink(e.target.checked)} />
            think
          </label>
          <button
            type="submit"
            className={loading ? "btn" : "btn primary"}
            disabled={!loading && !input.trim()}
          >
            {loading ? "Stop" : "Send"}
          </button>
        </form>
      </section>
    </main>
  );
}

function StatsLine({ stats }: { stats: Stats }) {
  const parts = [
    stats.ctxUsed != null &&
      `ctx ${stats.ctxUsed.toLocaleString()}${stats.ctxMax ? ` / ${stats.ctxMax.toLocaleString()}` : ""}`,
    `ttft ${Math.round(stats.ttftMs)}ms`,
    stats.genTokens != null && `${stats.genTokens} tok @ ${stats.genPerSec?.toFixed(1)} tok/s`,
    stats.promptTokens != null && `prompt ${stats.promptTokens} tok @ ${stats.promptPerSec?.toFixed(0)} tok/s`,
    `total ${(stats.totalMs / 1000).toFixed(1)}s`,
  ].filter(Boolean);
  return <div className="stats">{parts.join(" · ")}</div>;
}

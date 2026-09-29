"use client";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import HealthStatus from "./HealthStatus";
import Sidebar from "./Sidebar";

// Talks to llama-server directly (OpenAI-compatible) — no backend yet.
const LLM_URL = process.env.NEXT_PUBLIC_LLM_URL ?? "http://100.91.166.111:8081";
const LLM_API_KEY = process.env.NEXT_PUBLIC_LLM_API_KEY ?? "";

const SYSTEM_PROMPT = "You are Virgil, a helpful assistant for a homelab. Be concise and direct.";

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

  const [nCtx, setNCtx] = useState<number | undefined>();
  const [model, setModel] = useState<string | undefined>();

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Context window size (-c) and model name as configured on the server.
  useEffect(() => {
    fetch(`${LLM_URL}/props`)
      .then((r) => r.json())
      .then((p) => {
        setNCtx(p.default_generation_settings?.n_ctx);
        const path: string | undefined = p.model_alias || p.model_path;
        setModel(path?.split("/").pop()?.replace(/\.gguf$/, ""));
      })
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
    const start = performance.now();
    let ttftMs = 0;

    try {
      const res = await fetch(`${LLM_URL}/v1/chat/completions`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(LLM_API_KEY && { Authorization: `Bearer ${LLM_API_KEY}` }),
        },
        body: JSON.stringify({
          messages: [{ role: "system", content: SYSTEM_PROMPT }, ...history],
          stream: true,
          chat_template_kwargs: { enable_thinking: think },
        }),
        signal: controller.signal,
      });

      if (!res.ok || !res.body) {
        throw new Error(`HTTP ${res.status}: ${await res.text()}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      // SSE: one "data: {...}" line per chunk, terminated by "data: [DONE]".
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const payload = line.slice(6).trim();
          if (payload === "[DONE]") continue;

          const chunk = JSON.parse(payload);
          if (chunk.error) throw new Error(chunk.error.message ?? JSON.stringify(chunk.error));

          // "length" = generation ran out of room in the context window, not a natural stop.
          if (chunk.choices?.[0]?.finish_reason === "length") {
            updateLast((m) => ({ ...m, error: "Cut off: hit the context limit. Start a new chat (refresh)." }));
          }

          const delta = chunk.choices?.[0]?.delta ?? {};
          if ((delta.content || delta.reasoning_content) && !ttftMs) {
            ttftMs = performance.now() - start;
          }
          if (delta.reasoning_content) {
            updateLast((m) => ({ ...m, thinking: (m.thinking ?? "") + delta.reasoning_content }));
          }
          if (delta.content) {
            updateLast((m) => ({ ...m, content: m.content + delta.content }));
          }

          // llama-server attaches timings to the final chunk.
          const t = chunk.timings;
          if (t) {
            updateLast((m) => ({
              ...m,
              stats: {
                ttftMs,
                totalMs: performance.now() - start,
                // cache_n = history reused from the prompt cache; together with prompt_n
                // and predicted_n this is how much of the context window the chat now fills.
                ctxUsed: t.cache_n + t.prompt_n + t.predicted_n,
                ctxMax: nCtx,
                promptTokens: t.prompt_n,
                promptPerSec: t.prompt_per_second,
                genTokens: t.predicted_n,
                genPerSec: t.predicted_per_second,
              },
            }));
          }
        }
      }
    } catch (err) {
      const aborted = controller.signal.aborted;
      updateLast((m) => ({
        ...m,
        error: aborted ? "Stopped." : `Failed to reach model: ${(err as Error).message}`,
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

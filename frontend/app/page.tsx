"use client";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { useApi } from "@/hooks/ApiProvider";
import { useModel } from "@/hooks/useModel";
import { ApiError, streamChat } from "@/lib/api";

import HealthStatus from "./HealthStatus";
import Sidebar from "./Sidebar";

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
  // Set by the backend's `conversation` event on the first send; follow-up
  // messages go to this conversation. History lives server-side, not here.
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [think, setThink] = useState(false);
  const [loading, setLoading] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const api = useApi();
  // Model name for the sidebar. Undefined if the backend or llama-server is down.
  const model = useModel().data?.name ?? undefined;

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  function newChat() {
    abortRef.current?.abort();
    setMessages([]);
    setConversationId(null);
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

    setMessages((prev) => [...prev, { role: "user", content: text }, { role: "assistant", content: "" }]);
    setInput("");
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;
    // True once done/error arrives. The stream can stay open a moment longer
    // (title generation), but the reply is complete and the composer unlocks.
    let finished = false;
    const finish = () => {
      finished = true;
      // Only if a newer request hasn't taken over in the meantime.
      if (abortRef.current === controller) {
        abortRef.current = null;
        setLoading(false);
      }
    };

    try {
      // undefined is dropped from the JSON → no id starts a new conversation.
      const body = { conversation_id: conversationId ?? undefined, content: text, think };
      for await (const event of streamChat(api, body, controller.signal)) {
        switch (event.type) {
          case "conversation":
            setConversationId(event.id);
            break;
          case "thinking":
            updateLast((m) => ({ ...m, thinking: (m.thinking ?? "") + event.content }));
            break;
          case "token":
            updateLast((m) => ({ ...m, content: m.content + event.content }));
            break;
          case "done":
            finish();
            updateLast((m) => ({
              ...m,
              // "length" = generation ran out of room in the context window, not a natural stop.
              ...(event.finish_reason === "length" && {
                error: "Cut off: hit the context limit. Start a new chat (refresh).",
              }),
              stats: {
                ttftMs: event.ttft_ms ?? 0,
                totalMs: event.total_ms ?? 0,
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
            finish();
            updateLast((m) => ({ ...m, error: event.message }));
            break;
        }
      }

      // The backend always ends with done/error; if not, the connection dropped mid-reply.
      if (!finished) throw new Error("stream ended unexpectedly");
    } catch (err) {
      // The reply already finished; losing the connection during title
      // generation doesn't matter (the placeholder title stays).
      if (finished) return;
      const aborted = controller.signal.aborted;
      updateLast((m) => ({
        ...m,
        error: aborted
          ? "Stopped."
          : err instanceof ApiError
            ? err.detail
            : `Failed to reach backend: ${(err as Error).message}`,
      }));
    } finally {
      finish();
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

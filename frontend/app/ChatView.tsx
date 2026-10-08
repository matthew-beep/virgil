"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";
import { useChat, type ChatMessage } from "@/hooks/useChat";
import { useConversations } from "@/hooks/useConversations";
import type { DoneEvent } from "@/lib/api";

import HealthStatus from "./HealthStatus";

// The chat panel. Rendered by app/c/layout.tsx, not the page, so it stays mounted
// when the URL changes from /c/new to /c/{id} mid-reply (see hooks/useChat.ts).
export default function ChatView() {
  // Always set here: ChatView only renders under /c/[id].
  const routeId = useActiveConversationId()!;
  const router = useRouter();
  const { conversationId, status, messages, streaming, send, stop } = useChat(routeId, (id) =>
    router.replace(`/c/${id}`),
  );

  const [input, setInput] = useState("");
  const [think, setThink] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  // Follow new tokens only while the user is at the bottom; scrolling up to
  // read stops following until they scroll back down or send.
  const stickRef = useRef(true);

  function handleScroll() {
    const el = listRef.current;
    if (el) stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }

  useEffect(() => {
    stickRef.current = true;
  }, [conversationId]);

  useEffect(() => {
    const el = listRef.current;
    if (el && stickRef.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  // The title comes from the server (placeholder, then generated) via the list.
  const title =
    useConversations().data?.find((c) => c.id === conversationId)?.title ??
    (conversationId === "new" ? "New chat" : "");

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (streaming) {
      stop();
      return;
    }
    if (!input.trim()) return;
    stickRef.current = true;
    send(input, think);
    setInput("");
  }

  return (
    <section className="card chat">
      <header className="chat-head">
        <span className="chat-title">{title}</span>
        <HealthStatus />
      </header>
      <div className="messages" ref={listRef} onScroll={handleScroll}>
        {status === "loading" && <p className="empty">Loading…</p>}
        {status === "not-found" && (
          <p className="empty">
            This conversation doesn&apos;t exist. <Link href="/c/new">Start a new chat</Link>
          </p>
        )}
        {status === "load-error" && <p className="empty">Couldn&apos;t load this conversation.</p>}
        {status === "ready" && messages.length === 0 && <p className="empty">Say something to Virgil.</p>}

        {status === "ready" &&
          messages.map((msg, i) =>
            msg.role === "user" ? (
              <div key={msg.key} className="user">
                {msg.content}
              </div>
            ) : (
              <AssistantMessage
                key={msg.key}
                msg={msg}
                streaming={streaming && i === messages.length - 1}
              />
            ),
          )}
      </div>

      {status === "ready" && (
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
          <button type="submit" className={streaming ? "btn" : "btn primary"} disabled={!streaming && !input.trim()}>
            {streaming ? "Stop" : "Send"}
          </button>
        </form>
      )}
    </section>
  );
}

function AssistantMessage({ msg, streaming }: { msg: ChatMessage; streaming: boolean }) {
  return (
    <div className="assistant">
      {msg.thinking && (
        <details className="thinking" open={streaming && !msg.content}>
          <summary>Thinking</summary>
          <div>{msg.thinking}</div>
        </details>
      )}
      {msg.content ? (
        <div className="md">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
        </div>
      ) : (
        streaming && !msg.thinking && <div className="stats">…</div>
      )}
      {msg.error && <div className="error">{msg.error}</div>}
      {msg.stats && <StatsLine stats={msg.stats} />}
    </div>
  );
}

function StatsLine({ stats }: { stats: DoneEvent }) {
  const parts = [
    stats.ctx_used != null &&
      `ctx ${stats.ctx_used.toLocaleString()}${stats.ctx_max ? ` / ${stats.ctx_max.toLocaleString()}` : ""}`,
    `ttft ${Math.round(stats.ttft_ms ?? 0)}ms`,
    stats.gen_tokens != null && `${stats.gen_tokens} tok @ ${stats.gen_per_sec?.toFixed(1)} tok/s`,
    stats.prompt_tokens != null && `prompt ${stats.prompt_tokens} tok @ ${stats.prompt_per_sec?.toFixed(0)} tok/s`,
    `total ${((stats.total_ms ?? 0) / 1000).toFixed(1)}s`,
  ].filter(Boolean);
  return <div className="stats">{parts.join(" · ")}</div>;
}

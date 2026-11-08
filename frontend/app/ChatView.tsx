"use client";

import { motion } from "motion/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useLayoutEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";
import { useChat, type ChatMessage, type TurnDecision } from "@/hooks/useChat";
import { useConversations } from "@/hooks/useConversations";
import type { DoneEvent } from "@/lib/api";

import ChatViewport, { type ChatViewportHandle } from "./ChatViewport";
import { formatWhen } from "./formatWhen";
import Rise, { riseFrom, riseTo, riseTransition } from "./Rise";
import stripLeadColons from "./stripLeadColons";

// The chat panel. Rendered by app/c/layout.tsx, not the page, so it stays mounted
// when the URL changes from /c/new to /c/{id} mid-reply (see hooks/useChat.ts).
export default function ChatView() {
  // Always set here: ChatView only renders under /c/[id].
  const routeId = useActiveConversationId()!;
  const router = useRouter();
  const { conversationId, status, messages, streaming, reconnecting, unanswered, sendError, send, stop } = useChat(
    routeId,
    (id) => router.replace(`/c/${id}`),
  );

  const [input, setInput] = useState("");
  const viewportRef = useRef<ChatViewportHandle>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // Set on send; the layout effect below anchors the new turn once it renders.
  const anchorPending = useRef(false);

  // Opening a conversation, or switching to an empty one, starts at the bottom.
  // Not keyed on conversationId: it changes from "new" to the real id mid-reply.
  const empty = messages.length === 0;
  useLayoutEffect(() => {
    if (status === "ready") viewportRef.current?.pin();
  }, [status, empty]);

  // Declared after the pin effect so a first send in an empty chat anchors.
  useLayoutEffect(() => {
    if (!anchorPending.current) return;
    anchorPending.current = false;
    viewportRef.current?.anchorLastTurn();
  }, [messages]);

  // The composer grows with its text, up to its CSS max-height, then scrolls.
  // `status`: the composer only exists once the chat is ready.
  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [input, status]);

  // The title comes from the server (placeholder, then generated) via the list.
  const summary = useConversations().data?.find((c) => c.id === conversationId);
  const title = summary?.title ?? (conversationId === "new" ? "New chat" : "");

  // A follow-up chip puts its text in the composer, ready to edit or send.
  function fillComposer(text: string) {
    setInput(text);
    const el = inputRef.current;
    if (!el) return;
    el.focus();
    requestAnimationFrame(() => el.setSelectionRange(text.length, text.length));
  }

  // Follow-ups come from what the latest reply's last decision still didn't know.
  const last = messages[messages.length - 1];
  const followUps =
    !streaming && last?.role === "assistant" && !last.error ? (last.decisions?.at(-1)?.decision.unknown ?? []) : [];

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (streaming) {
      stop();
      return;
    }
    if (!input.trim()) return;
    anchorPending.current = true;
    const text = input;
    setInput("");
    // Not sent (a reply is already running, or the message is too long): put the
    // text back, unless the user has started typing something else.
    // Thinking is off: the composer no longer offers it (the backend still supports it).
    send(text, false).then((sent) => {
      if (!sent) setInput((current) => current || text);
    });
  }

  // Enter sends; Shift+Enter starts a new line. Not while an IME is composing
  // (Enter picks a candidate there), and not while a reply streams: Stop takes a
  // click, so a stray Enter can't cut the reply short.
  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
    e.preventDefault();
    if (!streaming) e.currentTarget.form?.requestSubmit();
  }

  return (
    <div className="stage bare">
      <Rise className="card chat">
        <header className="chat-head">
          <span className="chat-title">{title}</span>
          <span className="status-line">{summary ? `UPDATED ${formatWhen(summary.updated_at)}` : "NEW"}</span>
        </header>
        <ChatViewport ref={viewportRef}>
          {status === "loading" && <p className="empty">Loading…</p>}
          {status === "not-found" && (
            <p className="empty">
              This conversation doesn&apos;t exist. <Link href="/c/new">Start a new chat</Link>
            </p>
          )}
          {status === "load-error" && <p className="empty">Couldn&apos;t load this conversation.</p>}
          {status === "ready" && messages.length === 0 && <p className="empty">Say something to Virgil.</p>}

          {status === "ready" &&
            toTurns(messages).map((turn) => (
              <div key={turn[0].key} className="turn">
                {turn.map((msg) =>
                  msg.role === "user" ? (
                    <motion.div key={msg.key} className="user" initial={arrival(msg)} animate={riseTo} transition={riseTransition}>
                      {msg.content}
                    </motion.div>
                  ) : (
                    <AssistantMessage
                      key={msg.key}
                      msg={msg}
                      streaming={streaming && msg === messages[messages.length - 1]}
                      reconnecting={reconnecting && msg === messages[messages.length - 1]}
                      followUps={msg === last ? followUps : []}
                      onFollowUp={fillComposer}
                    />
                  ),
                )}
              </div>
            ))}

          {unanswered && (
            <div className="regenerate">
              {/* A live failure already shows its error on the reply above. */}
              {messages[messages.length - 1].role === "user" && <span className="error">No reply was saved.</span>}
              <button type="button" className="btn" onClick={() => send("", false, { regenerate: true })}>
                Regenerate
              </button>
            </div>
          )}

          {/* Same place as the regenerate row: under the last message. */}
          {sendError && (
            <div className="regenerate">
              <span className="error">{sendError}</span>
            </div>
          )}
        </ChatViewport>

        {status === "ready" && (
          <form className="composer" onSubmit={handleSubmit}>
            <textarea
              ref={inputRef}
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Message Virgil"
              aria-label="Message"
              autoFocus
            />
            {streaming ? (
              <button type="submit" className="btn">
                Stop
              </button>
            ) : (
              <button type="submit" className="btn primary send" aria-label="Send" disabled={!input.trim()}>
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </button>
            )}
          </form>
        )}
      </Rise>
    </div>
  );
}

// Rise when a message is sent here; history that loads just appears. On the message
// and not its .turn, because ChatViewport measures .turn to anchor it.
function arrival(msg: ChatMessage) {
  return msg.key.startsWith("local-") ? riseFrom : false;
}

// A turn is a user message and the replies after it, so a sent turn can be
// scrolled to the top as one block.
function toTurns(messages: ChatMessage[]): ChatMessage[][] {
  const turns: ChatMessage[][] = [];
  for (const msg of messages) {
    if (msg.role === "user" || turns.length === 0) turns.push([msg]);
    else turns[turns.length - 1].push(msg);
  }
  return turns;
}

function AssistantMessage({
  msg,
  streaming,
  reconnecting,
  followUps,
  onFollowUp,
}: {
  msg: ChatMessage;
  streaming: boolean;
  reconnecting: boolean;
  followUps: string[];
  onFollowUp: (text: string) => void;
}) {
  // The margin rule marks a reply filed to a page; nothing files one yet, so add
  // the `filed` class here once messages carry that.
  return (
    <motion.div className="assistant" initial={arrival(msg)} animate={riseTo} transition={riseTransition}>
      {msg.decisions?.map((step, i) => <ReasoningSummary key={i} step={step} />)}
      {msg.thinking && (
        <details className="thinking" open={streaming && !msg.content}>
          <summary>Thinking</summary>
          <div>{msg.thinking}</div>
        </details>
      )}
      {msg.content ? (
        <div className="md">
          <ReactMarkdown remarkPlugins={[remarkGfm, stripLeadColons]}>{msg.content}</ReactMarkdown>
        </div>
      ) : (
        streaming && !msg.thinking && !msg.status && <div className="stats">…</div>
      )}
      {msg.status && <div className="stats">{msg.status}</div>}
      {reconnecting && <div className="stats">Reconnecting…</div>}
      {msg.stopped && <div className="stats">Stopped</div>}
      {msg.truncated && <div className="stats">Truncated: ran out of room. Ask it to continue.</div>}
      {!!msg.dropped && (
        <div className="stats">
          Earlier messages not included: {msg.dropped} left out to fit the context window.
        </div>
      )}
      {msg.error && <div className="error">{msg.error}</div>}
      {msg.stats && <StatsLine stats={msg.stats} />}
      {followUps.length > 0 && (
        <div className="follow-ups">
          {followUps.map((text, i) => (
            <button key={i} type="button" className="follow-up" onClick={() => onFollowUp(text)}>
              {text}
            </button>
          ))}
        </div>
      )}
    </motion.div>
  );
}

// One pill line before the answer; opens (no card) onto the plan on a left rule.
// A button and a grid-rows transition rather than <details>, so it can animate open.
function ReasoningSummary({ step }: { step: TurnDecision }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const { objective, known = [], unknown = [], next_action, confidence } = step.decision;
  const pill = [
    `Planned in ${(step.latency_ms / 1000).toFixed(1)}s`,
    `${unknown.length} open ${unknown.length === 1 ? "question" : "questions"}`,
    confidence != null && `confidence ${confidence}`,
  ].filter(Boolean);
  return (
    <div className={`reasoning${open ? " open" : ""}`}>
      <button
        type="button"
        className="reasoning-pill"
        data-toggle
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
      >
        {pill.join(" · ")}
        <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      <div className="reasoning-body" id={id} inert={!open}>
        <div>
          <div className="reasoning-rule">
            {objective && (
              <section>
                <h4>Task</h4>
                <p>{objective}</p>
              </section>
            )}
            {unknown.length > 0 && (
              <section>
                <h4>Still open</h4>
                <ul>
                  {unknown.map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </section>
            )}
            {known.length > 0 && (
              <section>
                <h4>Known</h4>
                <ul>
                  {known.map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </section>
            )}
            {/* Nothing acts on ask_user yet: the reply went ahead anyway. */}
            {next_action === "ask_user" && <p className="reasoning-note">Wanted to ask you first.</p>}
          </div>
        </div>
      </div>
    </div>
  );
}

function StatsLine({ stats }: { stats: DoneEvent }) {
  const parts = [
    stats.decision_ms != null && `decision ${(stats.decision_ms / 1000).toFixed(1)}s`,
    stats.ctx_used != null &&
      `ctx ${stats.ctx_used.toLocaleString()}${stats.ctx_max ? ` / ${stats.ctx_max.toLocaleString()}` : ""}`,
    `ttft ${Math.round(stats.ttft_ms ?? 0)}ms`,
    stats.gen_tokens != null && `${stats.gen_tokens} tok @ ${stats.gen_per_sec?.toFixed(1)} tok/s`,
    stats.prompt_tokens != null && `prompt ${stats.prompt_tokens} tok @ ${stats.prompt_per_sec?.toFixed(0)} tok/s`,
    `total ${((stats.total_ms ?? 0) / 1000).toFixed(1)}s`,
  ].filter(Boolean);
  return <div className="stats">{parts.join(" · ")}</div>;
}

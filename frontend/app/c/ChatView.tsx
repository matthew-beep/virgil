"use client";

import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";
import { useAttachments } from "@/hooks/useAttachments";
import { useChat, type ChatMessage, type DecisionStep } from "@/hooks/useChat";
import { useConversation } from "@/hooks/useConversation";
import { useConversations } from "@/hooks/useConversations";
import { queryKeys } from "@/hooks/queryKeys";
import { useSeeWhileOpen } from "@/hooks/useTurns";

import { STAGE_PREFIXES, rendererFor, useKnownRefs } from "@/components/stage/renderers";
import { useStage } from "@/components/stage/StageProvider";
import { parseTarget, type Target } from "@/components/stage/targets";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Orb from "@/components/ui/Orb";
import { riseFrom, riseTo, riseTransition } from "@/components/ui/Rise";
import { formatWhen } from "@/lib/format/formatWhen";
import { MessageImages } from "./Attachments";
import ChatViewport, { type ChatViewportHandle } from "./ChatViewport";
import Citations, { citationsOf } from "./Citations";
import CodeExcerpts from "./CodeExcerpts";
import Composer from "./Composer";
import linkCitations from "./linkCitations";
import MessageToolbar from "./MessageToolbar";
import refChips, { OPEN_HASH } from "./refChips";
import revealWords from "./revealWords";
import TurnTrace from "./TurnTrace";
import stripLeadColons from "./stripLeadColons";

// The chat panel. Rendered by app/c/layout.tsx, not the page, so it stays mounted
// when the URL changes from /c/new to /c/{id} mid-reply (see hooks/useChat.ts).
export default function ChatView() {
  // Always set here: ChatView only renders under /c/[id].
  const routeId = useActiveConversationId()!;
  const router = useRouter();
  const searchParams = useSearchParams();
  const stage = useStage();
  const { conversationId, status, messages, streaming, reconnecting, unanswered, sendError, send, stop } = useChat(
    routeId,
    // The blank chat's stage moves to its new id, and ?open= stays in the URL.
    (id) => {
      stage.adopt(id);
      router.replace(`/c/${id}${window.location.search}`, { scroll: false });
    },
    // A reply's ui_action said open: the user asked to see it (Core Model §5.2).
    (target) => stage.apply({ action: "open", target }),
  );

  const known = useKnownRefs();

  // A reply may have made a diagram: check the list again, so its ref becomes a chip.
  const queryClient = useQueryClient();
  const wasStreaming = useRef(streaming);
  useEffect(() => {
    if (wasStreaming.current && !streaming) {
      queryClient.invalidateQueries({ queryKey: queryKeys.diagrams, exact: true });
    }
    wasStreaming.current = streaming;
  }, [streaming, queryClient]);

  // Open is seen: on opening, and when a reply finishes while it's open (Monitor §13.1).
  useSeeWhileOpen(conversationId === "new" ? null : { conversationId }, streaming);

  const [input, setInput] = useState("");
  const appliedAsk = useRef<string | null>(null);
  const askParam = searchParams.get("ask");
  useEffect(() => {
    if (routeId !== "new" || !askParam || appliedAsk.current === askParam) return;
    appliedAsk.current = askParam;
    setInput(askParam);
    requestAnimationFrame(() => {
      const el = askRef.current ?? inputRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(askParam.length, askParam.length);
    });
  }, [routeId, askParam]);
  // The composer's images, uploading as they're added (Image Chat §6).
  const attachments = useAttachments();
  // Files are being dragged over the chat: it shows where they'd land.
  const [dragging, setDragging] = useState(false);
  const viewportRef = useRef<ChatViewportHandle>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // The blank chat's composer. Its own ref: it lingers through its exit
  // animation after the thread composer mounts, and would null a shared ref.
  const askRef = useRef<HTMLTextAreaElement>(null);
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

  // Both composers grow with their text, up to their CSS max-height, then scroll.
  // `status` and `empty`: which composer exists depends on them.
  useLayoutEffect(() => {
    for (const el of [inputRef.current, askRef.current]) {
      if (!el) continue;
      el.style.height = "auto";
      el.style.height = `${el.scrollHeight}px`;
    }
  }, [input, status, empty]);

  // The title comes from the server (placeholder, then generated) via the list.
  // Until the list loads, or if this conversation isn't in it, the conversation
  // itself has them (the same query useChat loads it with, usually cached).
  const listed = useConversations().data?.find((c) => c.id === conversationId);
  const isNew = conversationId === "new";
  const detail = useConversation(listed || isNew ? null : conversationId).data;
  const summary = listed ?? (detail?.id === conversationId ? detail : undefined);
  // A blank chat shows no title: the opening speaks for itself.
  const title = summary?.title ?? "";

  // A follow-up chip puts its text in the composer, ready to edit or send.
  function fillComposer(text: string) {
    setInput(text);
    const el = inputRef.current;
    if (!el) return;
    el.focus();
    requestAnimationFrame(() => el.setSelectionRange(text.length, text.length));
  }

  // Follow-ups come from what the latest reply's last decision still didn't know.
  // Hidden for now (SHOW_FOLLOW_UPS): `unknown` reads as the model's open
  // questions, not as prompts the user would send.
  const last = messages[messages.length - 1];
  const followUps =
    SHOW_FOLLOW_UPS && !streaming && last?.role === "assistant" && !last.error ? openQuestions(last.steps) : [];

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (streaming) {
      stop();
      return;
    }
    // Waits for uploads: the send key is disabled then, and Enter does nothing.
    if (attachments.uploading || (!input.trim() && !attachments.ready.length)) return;
    anchorPending.current = true;
    const text = input;
    setInput("");
    // Images that failed to upload are dropped from the message, not sent.
    const taken = attachments.take();
    const images = taken.flatMap((image) => (image.status === "ready" ? [image.uploaded!] : []));
    // Not sent (a reply is already running, the message is too long, or an image
    // can't be sent): put the text and images back, unless the user has started
    // on something else. Sent: the message shows the server's copies instead.
    // Thinking is off: the composer no longer offers it (the backend still supports it).
    send(text, false, { images }).then((sent) => {
      if (sent) {
        attachments.release(taken);
        return;
      }
      setInput((current) => current || text);
      attachments.restore(taken);
    });
  }

  // Images dragged onto the chat land in the composer. Only drags carrying
  // files are taken over, so dragging text within the page works as before.
  function carriesFiles(e: React.DragEvent) {
    return status === "ready" && e.dataTransfer.types.includes("Files");
  }
  function handleDragOver(e: React.DragEvent) {
    if (!carriesFiles(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    setDragging(true);
  }
  function handleDragLeave(e: React.DragEvent) {
    // Leaving for a child of the chat isn't leaving the chat.
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
  }
  function handleDrop(e: React.DragEvent) {
    if (!carriesFiles(e)) return;
    e.preventDefault();
    setDragging(false);
    attachments.add(e.dataTransfer.files);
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
    <div className="chat-col" onDragOver={handleDragOver} onDragLeave={handleDragLeave} onDrop={handleDrop}>
      <Card className={dragging ? "chat dropping" : "chat"}>
        <header className="chat-head">
          <div className="chat-head-left">
            <span className="chat-title">{title}</span>
            {summary && (
              <span className="status-line" title={`Updated ${formatWhen(summary.updated_at)}`}>
                {formatWhen(summary.updated_at)}
              </span>
            )}
          </div>
          {/* Narrow screens only, while the chat covers the stage (Stage.css). */}
          {stage.stage.panes.length > 0 && (
            <Button size="sm" variant="ghost" className="stage-return" onClick={() => stage.setFront("stage")}>
              Stage
            </Button>
          )}
        </header>
        <ChatViewport ref={viewportRef}>
          {status === "loading" && (
            <p className="empty loading">
              <Orb kind="breathing" size={20} />
              Loading…
            </p>
          )}
          {status === "not-found" && (
            <p className="empty">
              This conversation doesn&apos;t exist. <Link href="/c/new">Start a new chat</Link>
            </p>
          )}
          {status === "load-error" && <p className="empty">Couldn&apos;t load this conversation.</p>}
          {status === "ready" &&
            toTurns(messages).map((turn) => (
              <div key={turn[0].key} className="turn">
                {turn.map((msg) =>
                  msg.role === "user" ? (
                    <motion.div
                      key={msg.key}
                      className="user-msg"
                      initial={live(msg) ? sentFrom : false}
                      animate={sentTo}
                      transition={sentTransition}
                    >
                      {msg.images?.length ? <MessageImages images={msg.images} /> : null}
                      {/* An image-only message has no text to show or copy. */}
                      {msg.content && <div className="user">{msg.content}</div>}
                      {msg.content && <MessageToolbar role="user" text={msg.content} />}
                    </motion.div>
                  ) : (
                    <AssistantMessage
                      key={msg.key}
                      msg={msg}
                      streaming={streaming && msg === messages[messages.length - 1]}
                      reconnecting={reconnecting && msg === messages[messages.length - 1]}
                      followUps={msg === last ? followUps : []}
                      onFollowUp={fillComposer}
                      known={known}
                    />
                  ),
                )}
              </div>
            ))}

          {unanswered && (
            <div className="regenerate">
              {/* A live failure already shows its error on the reply above. */}
              {messages[messages.length - 1].role === "user" && <span className="error">No reply was saved.</span>}
              <Button onClick={() => send("", false, { regenerate: true })}>
                Regenerate
              </Button>
            </div>
          )}

          {/* Same place as the regenerate row: under the last message. */}
          {sendError && (
            <div className="regenerate">
              <span className="error">{sendError}</span>
            </div>
          )}
        </ChatViewport>

        {/* A blank chat opens on a short greeting over one composer. The first send
            blurs it away while the message flies up into the thread. */}
        <AnimatePresence>
          {status === "ready" && empty && (
            <motion.div
              key="ask"
              className="ask"
              initial={riseFrom}
              animate={riseTo}
              exit={askExit}
              transition={riseTransition}
            >
              <h1 className="ask-title">What can I find for you?</h1>
              <Composer
                variant="ask"
                input={input}
                onInput={setInput}
                textareaRef={askRef}
                attachments={attachments}
                onSubmit={handleSubmit}
                onKeyDown={handleKeyDown}
                placeholder="Ask anything"
              />
            </motion.div>
          )}
        </AnimatePresence>

        {status === "ready" && !empty && (
          <Composer
            variant="thread"
            input={input}
            onInput={setInput}
            textareaRef={inputRef}
            attachments={attachments}
            streaming={streaming}
            onSubmit={handleSubmit}
            onKeyDown={handleKeyDown}
            placeholder="Message Virgil"
            // Slides up under the first message; an opened conversation just has it.
            motionProps={{
              initial: live(messages[0]) ? { opacity: 0, y: 10 } : false,
              animate: { opacity: 1, y: 0 },
              transition: { duration: 0.5, ease: SETTLE, delay: 0.3 },
            }}
          />
        )}
      </Card>
    </div>
  );
}

// Sent or streamed in this tab (useChat's local keys), not loaded from history.
// Only these animate in; history just appears.
function live(msg: ChatMessage | undefined) {
  return !!msg?.key.startsWith("local-");
}

// Arrivals glide in and settle: slower to finish than a plain rise.
const SETTLE = [0.2, 0.8, 0.2, 1] as const;

// The opening question leaves softly upward.
const askExit = { opacity: 0, filter: "blur(8px)", y: -18, scale: 0.97, transition: { duration: 0.45, ease: SETTLE } };

// A sent message flies up from the composer, large and soft, and lands. On the
// message and not its .turn, because ChatViewport measures .turn to anchor it.
const sentFrom = { opacity: 0, filter: "blur(6px)", y: 90, scale: 1.15 };
const sentTo = { opacity: 1, filter: "blur(0px)", y: 0, scale: 1 };
const sentTransition = { duration: 0.6, ease: SETTLE, delay: 0.12 };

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
  known,
}: {
  msg: ChatMessage;
  streaming: boolean;
  reconnecting: boolean;
  followUps: string[];
  onFollowUp: (text: string) => void;
  // Which refs exist, looked up once for the thread (renderers.tsx).
  known: (ref: string) => boolean;
}) {
  // Still deciding or running agents: the trace shows what's happening, so the
  // status line and the placeholder below stay out of the way.
  const working = streaming && !msg.content && !msg.thinking && !msg.error;
  const citations = citationsOf(msg.steps ?? []);
  // The margin rule marks a reply filed to a page; nothing files one yet, so add
  // the `filed` class here once messages carry that.
  return (
    <motion.div className="assistant" initial={live(msg) ? riseFrom : false} animate={riseTo} transition={riseTransition}>
      <div className="assistant-body">
        {(working || !!msg.steps?.length) && <TurnTrace
            steps={msg.steps ?? []}
            working={working}
            writing={streaming && !working}
            status={msg.status}
            startedAt={msg.startedAt}
          />}
        {msg.thinking && (
          <details className="thinking" open={streaming && !msg.content}>
            <summary>Thinking</summary>
            <div>{msg.thinking}</div>
          </details>
        )}
        {msg.content ? (
          <>
            {/* A reply arriving here softens in word by word (revealWords.ts). */}
            <div className={live(msg) ? "md reveal" : "md"}>
              <ReactMarkdown
                remarkPlugins={[
                  remarkGfm,
                  stripLeadColons,
                  [linkCitations, { citations }],
                  [refChips, { prefixes: STAGE_PREFIXES, known }],
                ]}
                components={MARKDOWN_COMPONENTS}
                rehypePlugins={live(msg) ? [revealWords] : []}
              >
                {msg.content}
              </ReactMarkdown>
            </div>
            {msg.steps && <CodeExcerpts steps={msg.steps} />}
            <Citations citations={citations} />
          </>
        ) : (
          streaming && !working && !msg.thinking && !msg.status && <div className="stats">…</div>
        )}
        {msg.stageTarget && <StageOffer target={msg.stageTarget} />}
        {msg.status && !working && <div className="stats">{msg.status}</div>}
        {reconnecting && <div className="stats">Reconnecting…</div>}
        {msg.stopped && <div className="stats">Stopped</div>}
        {msg.truncated && <div className="stats">Truncated: ran out of room. Ask it to continue.</div>}
        {!!msg.dropped && (
          <div className="stats">
            Earlier messages not included: {msg.dropped} left out to fit the context window.
          </div>
        )}
        {msg.error && <div className="error">{msg.error}</div>}
        {msg.content && !streaming && <MessageToolbar role="assistant" text={msg.content} stats={msg.stats} steps={msg.steps} />}
        {followUps.length > 0 && (
          <div className="follow-ups">
            {followUps.map((text, i) => (
              <button key={i} type="button" className="follow-up" onClick={() => onFollowUp(text)}>
                {text}
              </button>
            ))}
          </div>
        )}
      </div>
    </motion.div>
  );
}

// What the reply's turn read or made, from its tool calls rather than its text,
// so it's always real (Core Model §5.2). Clicking opens it, or brings its tab forward.
function StageOffer({ target }: { target: Target }) {
  const { apply } = useStage();
  const { Title } = rendererFor(target);
  const name = "ref" in target ? target.ref : "tasks";
  return (
    <Button size="sm" className="stage-offer" onClick={() => apply({ action: "open", target })}>
      Open <span className="stage-offer-ref">{name}</span>
      <span className="stage-offer-title">
        <Title target={target} />
      </span>
    </Button>
  );
}

// A ref chip (refChips.ts) opens its target on the stage; other links are links.
function MarkdownLink({ href, children, node: _node, ...props }: React.ComponentProps<"a"> & { node?: unknown }) {
  const { apply } = useStage();
  const target = href?.startsWith(OPEN_HASH) ? parseTarget(href.slice(OPEN_HASH.length)) : null;
  if (target)
    return (
      <button type="button" className="ref-chip" onClick={() => apply({ action: "open", target })}>
        {children}
      </button>
    );
  return (
    <a href={href} {...props}>
      {children}
    </a>
  );
}

const MARKDOWN_COMPONENTS: Components = { a: MarkdownLink };

// The orchestrator's open questions, but only from a decision that saw every
// result: when no decision followed an agent (it answered; Agent Loop's
// formality decision skipped), the earlier decision's list is stale.
// Off until follow-ups are written as prompts for the user (see ChatView).
const SHOW_FOLLOW_UPS = false;

function openQuestions(steps: ChatMessage["steps"]): string[] {
  if (!steps) return [];
  let i = steps.length - 1;
  while (i >= 0 && !(steps[i].kind === "decision" && !(steps[i] as DecisionStep).decision.agent)) i--;
  if (i < 0 || steps.slice(i + 1).some((s) => s.kind === "tool")) return [];
  return (steps[i] as DecisionStep).decision.unknown ?? [];
}

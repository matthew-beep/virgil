"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  ApiError,
  NetworkError,
  attachmentUrl,
  cancelJob,
  sendMessage,
  streamJob,
  type ApiClient,
  type Decision,
  type DoneEvent,
  type Message,
  type ToolCallEvent,
} from "@/lib/api";

import { toTarget, type Target } from "@/components/stage/targets";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";
import { useConversation } from "./useConversation";

// One step the turn behind a reply took, in order: a decision, or a tool an agent
// ran. The same from the stream (decision / tool_call events) and from saved
// decision_log rows. See docs/specs/"Agent Loop.md" §3.6-§3.7.
//
// A saved decision keeps the form's shape from when it was written, so any field
// can be missing. `agent` is set on a model-loop agent's own decisions (slice 2);
// without it, the orchestrator decided.
export type DecisionStep = {
  kind: "decision";
  // A model-loop agent's own decisions (`agent` set) hold `calls` (what it asked
  // for) or `findings` (its final text) instead of the orchestrator's form.
  decision: Partial<Decision> & {
    agent?: string;
    calls?: { name: string; arguments: string }[];
    findings?: string | null;
    outcome?: "answered" | "partial" | "not_found" | null;
    excerpts?: Excerpt[];
    citations?: Citation[];
  };
  latency_ms: number;
};
// Exact lines an agent's findings cite, copied by the backend from what GitHub
// returned (app/agents/excerpts.py). Rendered as code blocks under the reply.
export type Excerpt = { repo: string; path: string; ref: string; start: number; end: number; code: string; cut: boolean };
// A page an agent's findings cite as [n], numbered for the turn by the backend
// from what its tools read (app/agents/citations.py). Listed under the reply.
export type Citation = { n: number; url: string; title: string | null; date: string | null };

export type ToolStep = { kind: "tool" } & Omit<ToolCallEvent, "type">;
export type TurnStep = DecisionStep | ToolStep;

// An image on a message, ready to render: `src` is where the browser loads it,
// and the size lets the page lay it out before it arrives.
// `known` is what later turns are told about it: vision_agent's notes, then
// the caption (Image Chat §6). Empty until something has looked.
export type ShownImage = { id: string; width: number; height: number; src: string; known: string[] };

// One message as shown on screen. Thinking text comes from the stream and isn't
// stored, so it exists only for replies streamed in this session. Stats are saved
// with a reply that finished, so a reload keeps them.
export type ChatMessage = {
  key: string;
  role: "user" | "assistant";
  // Empty for a message that's only images.
  content: string;
  // A user message's images (docs/specs/"Image Chat.md" §6).
  images?: ShownImage[];
  // From the stream while the reply runs, from decision_log once it's loaded.
  steps?: TurnStep[];
  thinking?: string;
  stats?: DoneEvent;
  error?: string;
  // Cut short by stop; what's shown is what was saved.
  stopped?: boolean;
  // Ran out of room in the context window; saved as far as it got.
  truncated?: boolean;
  // What the job is doing besides generating ("Summarizing conversation…"),
  // until the reply's next chunk or its end. Live only.
  status?: string;
  // Oldest messages left out of this reply's prompt (summarizing failed). Live only.
  dropped?: number;
  // When the reply's job started (epoch ms), so the trace's timer counts from
  // there and not from when this screen began showing it. Live only.
  startedAt?: number;
  // What the reply's turn read or made that the stage can show: from its
  // ui_action while it runs, from the reply's stage_target once it's loaded.
  // Shown as an "Open" button; only a live "open" opens it (Core Model §5.2).
  stageTarget?: Target;
};

export type ChatStatus = "loading" | "not-found" | "load-error" | "ready";

// One reply this screen is following. `jobId` is null until POST /api/chat
// answers; `stopRequested` is set if Stop was pressed before that.
// `joined`: a reply that was already running when this screen opened the
// conversation. Its ui_action doesn't open the stage: a reload never opens anything.
type Stream = { controller: AbortController; jobId: string | null; stopRequested: boolean; joined: boolean };

// The chat on screen: its messages, the reply streaming into it, and sending.
//
// `routeId` is the conversation the URL points at ("new" for a blank chat).
// A reply runs as a job on the server: sending starts it (POST /api/chat) and
// the screen follows its events (streamJob). Opening a conversation with a
// reply running joins it. Stop cancels the job (the partial reply is saved);
// leaving the conversation only stops following, and the job runs on.
// The hook lives in app/c/layout.tsx so it stays mounted while the URL changes
// from /c/new to /c/{id} on the first send. See docs/specs/"Conversations and Chat.md" §6.
export function useChat(routeId: string, onCreated: (id: string) => void, onOpen: (target: Target) => void) {
  const api = useApi();
  const queryClient = useQueryClient();

  // The conversation on screen: "new", or its id. Changes ahead of the URL when
  // a new conversation is created, so the URL catching up isn't mistaken for a switch.
  const [shownId, setShownId] = useState(routeId);
  const shownIdRef = useRef(routeId);
  // The conversation whose saved messages are in `messages` (loaded, or created here).
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  // The stream dropped and streamJob is reconnecting.
  const [reconnecting, setReconnecting] = useState(false);
  // The last send was refused with nothing saved (too long for the context
  // window). Cleared by the next send or a switch.
  const [sendError, setSendError] = useState<string | null>(null);
  const streamRef = useRef<Stream | null>(null);
  const nextKey = useRef(0);
  const key = useCallback(() => `local-${nextKey.current++}`, []);
  // Latest callback without re-creating `send` when the caller passes a new function.
  const onCreatedRef = useRef(onCreated);
  const onOpenRef = useRef(onOpen);
  useEffect(() => {
    onCreatedRef.current = onCreated;
    onOpenRef.current = onOpen;
  }, [onCreated, onOpen]);

  const refreshList = useCallback(
    () => queryClient.invalidateQueries({ queryKey: queryKeys.conversations, exact: true }),
    [queryClient],
  );

  // Show the conversation as the server has it, joining its reply if one is running.
  const reload = useCallback(() => {
    setLoadedId(null);
    queryClient.invalidateQueries({ queryKey: queryKeys.conversation(shownIdRef.current), exact: true });
  }, [queryClient]);

  // Stop following the reply in progress (if any). The job itself runs on.
  const cancelStream = useCallback(() => {
    const stream = streamRef.current;
    streamRef.current = null;
    stream?.controller.abort();
    setStreaming(false);
    setReconnecting(false);
  }, []);

  // The URL now points at a different conversation than the one on screen: switch.
  useEffect(() => {
    if (routeId === shownIdRef.current) return;
    cancelStream();
    shownIdRef.current = routeId;
    setShownId(routeId);
    setLoadedId(null);
    setMessages([]);
    setSendError(null);
  }, [routeId, cancelStream]);

  useEffect(() => cancelStream, [cancelStream]);

  // Ask the server to stop a job. If it can't be reached, at least stop
  // following, so the composer unlocks.
  const requestCancel = useCallback(
    (stream: Stream, jobId: string) => {
      cancelJob(api, jobId).catch(() => {
        if (streamRef.current !== stream) return;
        setMessages((prev) => [
          ...prev.slice(0, -1),
          { ...prev[prev.length - 1], error: "Couldn't reach the backend to stop the reply." },
        ]);
        cancelStream();
      });
    },
    [api, cancelStream],
  );

  // Read a reply job's events into the last message (an assistant message the
  // caller has already added) until `end`.
  const follow = useCallback(
    async (stream: Stream, jobId: string) => {
      stream.jobId = jobId;
      // False once this reply finished, was stopped, or the user switched away.
      const isCurrent = () => streamRef.current === stream;
      const updateLast = (patch: (m: ChatMessage) => ChatMessage) => {
        if (!isCurrent()) return;
        setMessages((prev) => (prev.length ? [...prev.slice(0, -1), patch(prev[prev.length - 1])] : prev));
      };
      // done/error/cancelled ends the reply. The stream stays open until `end`
      // (title generation), but the composer unlocks now.
      let finished = false;
      // Answer text arrived on this stream. A stop with none saved nothing
      // (stopped while thinking, or the job had left the server's memory and
      // `cancelled` came from its row): show the conversation as saved.
      let gotAnswer = false;
      const finish = () => {
        finished = true;
        if (isCurrent()) {
          streamRef.current = null;
          setStreaming(false);
          setReconnecting(false);
        }
      };

      try {
        for await (const event of streamJob(api, jobId, {
          signal: stream.controller.signal,
          onReconnecting: (on) => isCurrent() && setReconnecting(on),
        })) {
          switch (event.type) {
            case "status":
              updateLast((m) => ({ ...m, status: event.message }));
              break;
            case "decision":
              updateLast((m) => ({
                ...m,
                status: undefined,
                steps: [
                  ...(m.steps ?? []),
                  { kind: "decision", decision: event.decision, latency_ms: event.latency_ms },
                ],
              }));
              break;
            case "agent_decision":
              // A model-loop agent's own decision: what it called, or its findings.
              updateLast((m) => ({
                ...m,
                status: undefined,
                steps: [
                  ...(m.steps ?? []),
                  { kind: "decision", decision: event.decision as DecisionStep["decision"], latency_ms: event.latency_ms },
                ],
              }));
              break;
            case "tool_call": {
              const { type: _, ...step } = event;
              updateLast((m) => ({ ...m, status: undefined, steps: [...(m.steps ?? []), { kind: "tool", ...step }] }));
              break;
            }
            case "ui_action": {
              // After the agents, before the reply: what the turn read or made.
              const target = toTarget(event.target);
              if (!target) break;
              updateLast((m) => ({ ...m, stageTarget: target }));
              if (event.action === "open" && !stream.joined && isCurrent()) onOpenRef.current(target);
              break;
            }
            case "thinking":
              updateLast((m) => ({ ...m, status: undefined, thinking: (m.thinking ?? "") + event.content }));
              break;
            case "token":
              gotAnswer = true;
              updateLast((m) => ({ ...m, status: undefined, content: m.content + event.content }));
              break;
            case "done":
              // No stats: rebuilt from the jobs row with none of the reply.
              if (event.finish_reason === undefined) {
                if (isCurrent()) reload();
                finish();
                break;
              }
              // "length" = ran out of room in the context window, not a natural stop.
              // The reply is saved with truncated = true, so this matches a reload.
              updateLast((m) => ({
                ...m,
                status: undefined,
                stats: event,
                truncated: event.finish_reason === "length",
                dropped: event.dropped_messages,
              }));
              finish();
              break;
            case "error":
              updateLast((m) => ({ ...m, status: undefined, error: event.message }));
              finish();
              break;
            case "cancelled":
              if (!gotAnswer) {
                if (isCurrent()) reload();
              } else {
                updateLast((m) => ({ ...m, status: undefined, stopped: true }));
              }
              finish();
              break;
          }
        }
      } catch (err) {
        // After done/error the reply is complete; losing the connection during title
        // generation doesn't matter (the placeholder title stays).
        if (!finished) {
          // Aborted = the user switched away; nothing to show.
          if (!stream.controller.signal.aborted) updateLast((m) => ({ ...m, error: describe(err) }));
        }
      } finally {
        finish();
        // New ordering, and the generated title after a first reply.
        refreshList();
      }
    },
    [api, refreshList, reload],
  );

  // Load a conversation's saved messages when it's opened, and join its reply
  // if one is running: the stream starts with the reply so far, then goes live.
  const needsLoad = shownId !== "new" && loadedId !== shownId;
  const conversation = useConversation(needsLoad ? shownId : null);
  const { data, isFetching, error } = conversation;
  useEffect(() => {
    // Wait out a background refetch so a stale cached copy is never shown, and
    // don't fall back to one when that refetch fails: the model sees the server's
    // history, so the screen must too.
    if (!(needsLoad && data?.id === shownId && !isFetching && !error)) return;
    const saved = data.messages.map((m) => fromSaved(api, m));
    setLoadedId(shownId);
    const jobId = data.active_job_id;
    if (!jobId) {
      setMessages(saved);
      return;
    }
    // The job started when its question was saved. Capped at now in case the
    // server's clock runs ahead of this one.
    const asked = data.messages[data.messages.length - 1]?.created_at;
    const startedAt = asked ? Math.min(Date.parse(asked), Date.now()) : undefined;
    setMessages([...saved, { key: key(), role: "assistant", content: "", startedAt }]);
    // Already following it (StrictMode runs this effect twice in development).
    if (streamRef.current?.jobId === jobId) return;
    cancelStream();
    const stream: Stream = { controller: new AbortController(), jobId, stopRequested: false, joined: true };
    streamRef.current = stream;
    setStreaming(true);
    follow(stream, jobId);
  }, [needsLoad, data, isFetching, error, shownId, key, cancelStream, follow, api]);

  const status: ChatStatus =
    shownId === "new" || loadedId === shownId
      ? "ready"
      : error instanceof ApiError && error.status === 404
        ? "not-found"
        : error
          ? "load-error"
          : "loading";

  // The last question has no saved reply: a failed reply on screen (no answer
  // text), or none at all after a reload. Regenerate is offered.
  const last = messages[messages.length - 1];
  const unanswered = status === "ready" && !streaming && !!last && (last.role === "user" || !last.content);

  // Send a message, or (regenerate) answer the unanswered last question again
  // without a new one, and follow the reply. Resolves false when it wasn't sent
  // and nothing was saved, so the caller can put the text and images back: a
  // reply is already running (another tab; the screen then joins it), the
  // message is too long for the context window, or an image can't be sent
  // (`sendError` says why). `images` are uploaded already (useAttachments).
  const send = useCallback(
    async (
      text: string,
      think: boolean,
      { regenerate = false, images = [] as Omit<ShownImage, "src" | "known">[] } = {},
    ): Promise<boolean> => {
      const content = text.trim();
      if ((!regenerate && !content && !images.length) || streamRef.current) return true;
      setSendError(null);

      const stream: Stream = { controller: new AbortController(), jobId: null, stopRequested: false, joined: false };
      streamRef.current = stream;
      const reply: ChatMessage = { key: key(), role: "assistant", content: "", startedAt: Date.now() };
      setMessages((prev) =>
        regenerate
          ? [...withoutFailedReply(prev), reply]
          : [...prev, { key: key(), role: "user", content, images: images.map((i) => shown(api, i)) }, reply],
      );
      setStreaming(true);

      const isNew = shownIdRef.current === "new";
      let started;
      try {
        started = await sendMessage(
          api,
          regenerate
            ? { conversation_id: shownIdRef.current, think, regenerate: true, attachment_ids: [] }
            : {
                conversation_id: isNew ? undefined : shownIdRef.current,
                // Omitted for an image-only message: the backend wants no empty content.
                content: content || undefined,
                attachment_ids: images.map((i) => i.id),
                think,
                regenerate: false,
              },
        );
      } catch (err) {
        if (streamRef.current !== stream) return true;
        streamRef.current = null;
        setStreaming(false);
        if (err instanceof ApiError && err.status === 409) {
          // Nothing was saved. A reply is running (reload joins it) or, when
          // regenerating, the question was already answered (reload shows it).
          reload();
          return false;
        }
        // 413: too long for the context window. 400: an image is no longer
        // available (sent from another tab, or removed by the startup cleanup).
        if (err instanceof ApiError && (err.status === 413 || err.status === 400)) {
          // Nothing was saved: take the question and its empty reply back off the
          // screen. A regenerate only added the reply; its question stays.
          setMessages((prev) => prev.slice(0, regenerate ? -1 : -2));
          setSendError(err.detail);
          return false;
        }
        setMessages((prev) => [...prev.slice(0, -1), { ...prev[prev.length - 1], error: describe(err) }]);
        return true;
      }

      // Switched to another conversation while sending: the reply runs on
      // without this screen. A new conversation still needs to reach the list.
      if (streamRef.current !== stream) {
        refreshList();
        return true;
      }
      if (isNew) {
        const id = started.conversation_id;
        // Point the screen at the new conversation before the URL changes, so
        // the URL catching up isn't treated as a switch.
        shownIdRef.current = id;
        setShownId(id);
        setLoadedId(id);
        onCreatedRef.current(id);
      }
      // A new conversation reaches the list; any reply starts its row's
      // running indicator now rather than at the next poll (up to 45s idle).
      refreshList();
      // Stop pressed while sending: cancel now that there's a job to cancel.
      if (stream.stopRequested) requestCancel(stream, started.job_id);
      await follow(stream, started.job_id);
      return true;
    },
    [api, key, follow, refreshList, reload, requestCancel],
  );

  // Stop the reply in progress: cancel the job and keep following, so the
  // stream ends with `cancelled` once the partial reply is saved.
  const stop = useCallback(() => {
    const stream = streamRef.current;
    if (!stream || stream.stopRequested) return;
    stream.stopRequested = true;
    // Still sending: send() cancels once the job id arrives.
    if (stream.jobId) requestCancel(stream, stream.jobId);
  }, [requestCancel]);

  return { conversationId: shownId, status, messages, streaming, reconnecting, unanswered, sendError, send, stop };
}

// A saved decision_log row as a step. A row without `kind` is a decision (rows from
// before tool steps); a kind this build doesn't know is skipped, not an error.
function toStep(row: Message["decisions"][number]): TurnStep[] {
  const { kind = "decision", ...rest } = row.decision as { kind?: string } & Record<string, unknown>;
  if (kind === "decision") return [{ kind, decision: rest as DecisionStep["decision"], latency_ms: row.latency_ms }];
  if (kind === "tool") return [{ kind, ...(rest as Omit<ToolStep, "kind" | "latency_ms">), latency_ms: row.latency_ms }];
  return [];
}

// Drop a trailing reply that never got answer text (it wasn't saved).
function withoutFailedReply(messages: ChatMessage[]): ChatMessage[] {
  const last = messages[messages.length - 1];
  return last?.role === "assistant" && !last.content ? messages.slice(0, -1) : messages;
}

function fromSaved(api: ApiClient, m: Message): ChatMessage {
  return {
    key: String(m.id),
    role: m.role,
    content: m.content,
    images: m.attachments.length ? m.attachments.map((a) => shown(api, a)) : undefined,
    steps: m.decisions.flatMap(toStep),
    // Saved with the reply when it finished (messages.stats); older replies have none.
    stats: m.stats ? { type: "done", ...m.stats } : undefined,
    stopped: m.stopped,
    truncated: m.truncated,
    stageTarget: toTarget(m.stage_target) ?? undefined,
  };
}

function shown(
  api: ApiClient,
  image: { id: string; width: number; height: number; notes?: string | null; caption?: string | null },
): ShownImage {
  const known = [...(image.notes ? image.notes.split("\n") : []), ...(image.caption ? [image.caption] : [])];
  return { id: image.id, width: image.width, height: image.height, src: attachmentUrl(api, image.id), known };
}

function describe(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  if (err instanceof NetworkError) return "Can't reach the backend.";
  return (err as Error).message;
}

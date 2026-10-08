"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, NetworkError, streamChat, type DoneEvent, type Message } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";
import { useConversation } from "./useConversation";

// One message as shown on screen. Thinking text and stats come from the stream and
// aren't stored, so they exist only for replies streamed in this session.
export type ChatMessage = {
  key: string;
  role: "user" | "assistant";
  content: string;
  thinking?: string;
  stats?: DoneEvent;
  error?: string;
};

export type ChatStatus = "loading" | "not-found" | "load-error" | "ready";

type Stream = { controller: AbortController };

// The chat on screen: its messages, the reply streaming into it, and sending.
//
// `routeId` is the conversation the URL points at ("new" for a blank chat).
// Phase 1a: the request that streams the reply is also what runs the model, so
// this hook must stay mounted while the URL changes from /c/new to /c/{id} on
// the first send — it lives in app/c/layout.tsx for that reason. Switching to a
// different conversation cancels a reply in progress.
// See docs/specs/"Conversations and Chat.md" §5.
export function useChat(routeId: string, onCreated: (id: string) => void) {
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
  const streamRef = useRef<Stream | null>(null);
  const nextKey = useRef(0);
  // Latest callback without re-creating `send` when the caller passes a new function.
  const onCreatedRef = useRef(onCreated);
  useEffect(() => {
    onCreatedRef.current = onCreated;
  }, [onCreated]);

  const refreshList = useCallback(
    () => queryClient.invalidateQueries({ queryKey: queryKeys.conversations, exact: true }),
    [queryClient],
  );

  // Abort the reply in progress (if any) and stop listening to it.
  const cancelStream = useCallback(() => {
    const stream = streamRef.current;
    streamRef.current = null;
    stream?.controller.abort();
    setStreaming(false);
  }, []);

  // The URL now points at a different conversation than the one on screen: switch.
  useEffect(() => {
    if (routeId === shownIdRef.current) return;
    cancelStream();
    shownIdRef.current = routeId;
    setShownId(routeId);
    setLoadedId(null);
    setMessages([]);
  }, [routeId, cancelStream]);

  useEffect(() => cancelStream, [cancelStream]);

  // Load a conversation's saved messages when it's opened.
  const needsLoad = shownId !== "new" && loadedId !== shownId;
  const conversation = useConversation(needsLoad ? shownId : null);
  const { data, isFetching, error } = conversation;
  useEffect(() => {
    // Wait out a background refetch so a stale cached copy is never shown, and
    // don't fall back to one when that refetch fails: the model sees the server's
    // history, so the screen must too.
    if (needsLoad && data?.id === shownId && !isFetching && !error) {
      setMessages(data.messages.map(fromSaved));
      setLoadedId(shownId);
    }
  }, [needsLoad, data, isFetching, error, shownId]);

  const status: ChatStatus =
    shownId === "new" || loadedId === shownId
      ? "ready"
      : error instanceof ApiError && error.status === 404
        ? "not-found"
        : error
          ? "load-error"
          : "loading";

  const send = useCallback(
    async (text: string, think: boolean) => {
      const content = text.trim();
      if (!content || streamRef.current) return;

      const stream: Stream = { controller: new AbortController() };
      streamRef.current = stream;
      // False once this reply finished, was stopped, or the user switched away.
      const isCurrent = () => streamRef.current === stream;
      // Patch the in-progress assistant message (always the last one).
      const updateLast = (patch: (m: ChatMessage) => ChatMessage) => {
        if (!isCurrent()) return;
        setMessages((prev) => (prev.length ? [...prev.slice(0, -1), patch(prev[prev.length - 1])] : prev));
      };
      // done/error ends the reply. The stream can stay open a moment longer
      // (title generation), but the composer unlocks now.
      let finished = false;
      const finish = () => {
        finished = true;
        if (isCurrent()) {
          streamRef.current = null;
          setStreaming(false);
        }
      };

      const key = () => `local-${nextKey.current++}`;
      setMessages((prev) => [
        ...prev,
        { key: key(), role: "user", content },
        { key: key(), role: "assistant", content: "" },
      ]);
      setStreaming(true);

      const conversationId = shownIdRef.current === "new" ? undefined : shownIdRef.current;
      try {
        for await (const event of streamChat(
          api,
          { conversation_id: conversationId, content, think },
          stream.controller.signal,
        )) {
          switch (event.type) {
            case "conversation":
              if (!isCurrent()) break;
              // Point the screen at the new conversation before the URL changes, so
              // the URL catching up isn't treated as a switch.
              shownIdRef.current = event.id;
              setShownId(event.id);
              setLoadedId(event.id);
              refreshList();
              onCreatedRef.current(event.id);
              break;
            case "thinking":
              updateLast((m) => ({ ...m, thinking: (m.thinking ?? "") + event.content }));
              break;
            case "token":
              updateLast((m) => ({ ...m, content: m.content + event.content }));
              break;
            case "done":
              updateLast((m) => ({
                ...m,
                stats: event,
                // "length" = ran out of room in the context window, not a natural stop.
                ...(event.finish_reason === "length" && {
                  error: "Cut off: hit the context limit. Start a new chat.",
                }),
              }));
              finish();
              break;
            case "error":
              updateLast((m) => ({ ...m, error: event.message }));
              finish();
              break;
          }
        }
        // The backend always ends with done/error; if not, the connection dropped mid-reply.
        if (!finished) throw new Error("The connection dropped mid-reply.");
      } catch (err) {
        // After done/error the reply is complete; losing the connection during title
        // generation doesn't matter (the placeholder title stays).
        if (!finished) {
          updateLast((m) => ({ ...m, error: stream.controller.signal.aborted ? "Stopped." : describe(err) }));
        }
      } finally {
        finish();
        // New ordering, and the generated title after a first reply.
        refreshList();
      }
    },
    [api, refreshList],
  );

  // Stop the reply in progress. Phase 1a: the partial reply isn't saved.
  const stop = useCallback(() => streamRef.current?.controller.abort(), []);

  return { conversationId: shownId, status, messages, streaming, send, stop };
}

function fromSaved(m: Message): ChatMessage {
  return { key: String(m.id), role: m.role, content: m.content };
}

function describe(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  if (err instanceof NetworkError) return "Can't reach the backend.";
  return (err as Error).message;
}

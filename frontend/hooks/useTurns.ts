"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect } from "react";

import { getTimeline, listTurns, markSeen, type MarkSeen } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// Polling cadence while a turn is running (Monitor.md §4): the server's merge
// stays the only one, and TanStack Query pauses polling in background tabs.
const TIMELINE_POLL_MS = 1_000;
const CONVERSATION_TURNS_POLL_MS = 2_000;

// Recent turns, newest first (GET /api/jobs). The Turns tab refetches it as
// jobs start and end on the Monitor feed.
export function useTurns() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.turns,
    queryFn: ({ signal }) => listTurns(api, { limit: 50 }, signal),
    staleTime: 0,
  });
}

// One conversation's turns, newest first (GET /api/jobs?conversation_id=):
// the Details panel lists them all, not only those in Home's recent 50.
export function useConversationTurns(
  conversationId: string | null,
  { poll = false }: { poll?: boolean } = {},
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.conversationTurns(conversationId ?? ""),
    queryFn: ({ signal }) => listTurns(api, { conversation_id: conversationId!, limit: 50 }, signal),
    enabled: conversationId !== null,
    staleTime: 0,
    refetchInterval: poll
      ? (q) => (q.state.data?.some((t) => t.status === "running") ? CONVERSATION_TURNS_POLL_MS : false)
      : false,
  });
}

// Mark jobs seen (docs/specs/Monitor.md §13.1), then refetch the turn lists and
// the sidebar's so the new marks go. Best effort: a failure leaves them unseen.
export function useMarkSeen() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useCallback(
    async (target: MarkSeen) => {
      try {
        const { marked } = await markSeen(api, target);
        if (marked)
          await Promise.all([
            queryClient.invalidateQueries({
              queryKey: queryKeys.turns,
              // The lists, not every cached timeline under "turns".
              predicate: (q) => q.queryKey.at(-1) !== "timeline",
            }),
            queryClient.invalidateQueries({ queryKey: queryKeys.conversations, exact: true }),
          ]);
      } catch {
        // Unseen a while longer.
      }
    },
    [api, queryClient],
  );
}

// Mark a conversation's or a job's turns seen while it's on screen: when it
// opens, and again each time `again` changes (a reply finishing while it's open).
export function useSeeWhileOpen(target: { conversationId: string } | { jobId: string } | null, again?: unknown) {
  const mark = useMarkSeen();
  const conversationId = target && "conversationId" in target ? target.conversationId : null;
  const jobId = target && "jobId" in target ? target.jobId : null;
  useEffect(() => {
    if (conversationId) mark({ conversation_id: conversationId });
    else if (jobId) mark({ job_ids: [jobId] });
  }, [mark, conversationId, jobId, again]);
}

// One turn start to finish (GET /api/jobs/{id}/timeline): its events, steps and
// server lines. Pass { poll: true } to keep refetching while it runs.
export function useTimeline(
  jobId: string | null,
  { poll = false }: { poll?: boolean } = {},
) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.timeline(jobId ?? ""),
    queryFn: ({ signal }) => getTimeline(api, jobId!, signal),
    enabled: jobId !== null,
    staleTime: 0,
    retry: false,
    refetchInterval: poll
      ? (q) => (q.state.data?.status === "running" ? TIMELINE_POLL_MS : false)
      : false,
  });
}

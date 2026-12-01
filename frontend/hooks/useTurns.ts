"use client";

import { useQuery } from "@tanstack/react-query";

import { getTimeline, listTurns } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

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
export function useConversationTurns(conversationId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.conversationTurns(conversationId ?? ""),
    queryFn: ({ signal }) => listTurns(api, { conversation_id: conversationId!, limit: 50 }, signal),
    enabled: conversationId !== null,
    staleTime: 0,
  });
}

// One turn start to finish (GET /api/jobs/{id}/timeline): its events, steps and
// server lines. The turn view refetches it while the turn runs.
export function useTimeline(jobId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.timeline(jobId ?? ""),
    queryFn: ({ signal }) => getTimeline(api, jobId!, signal),
    enabled: jobId !== null,
    staleTime: 0,
    retry: false,
  });
}

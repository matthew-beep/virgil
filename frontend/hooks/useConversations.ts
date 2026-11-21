"use client";

import { useQuery } from "@tanstack/react-query";

import { listConversations } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";
import { isJobFeedLive } from "./useJobFeed";

// While any reply is running, and otherwise: how often to refetch. The slow
// one catches a reply started elsewhere (another tab or device). While the
// sidebar's live feed is connected (useJobFeed) it says when replies start and
// end, so only the slow one runs, as a fallback. docs/specs/Monitor.md §14 steps 0, 3.
const POLL_RUNNING_MS = 3_000;
const POLL_IDLE_MS = 45_000;

// The sidebar list, most recently active first. useChat refetches it when a
// conversation is created and when each reply's stream closes (new order, titles).
// Polled too, so each row's running indicator (active_job_id) comes and goes.
export function useConversations() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.conversations,
    queryFn: ({ signal }) => listConversations(api, signal),
    refetchInterval: (query) =>
      !isJobFeedLive() && query.state.data?.some((c) => c.active_job_id) ? POLL_RUNNING_MS : POLL_IDLE_MS,
  });
}

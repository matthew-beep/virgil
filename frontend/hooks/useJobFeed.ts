"use client";

import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { streamMonitor, type ConversationSummary, type MonitorJob } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// Whether the feed is connected right now. useConversations polls slowly while
// it is: the feed says when a reply starts or ends, the poll is only a fallback.
let live = false;

export function isJobFeedLive(): boolean {
  return live;
}

// The sidebar's live feed of job starts and ends (docs/specs/Monitor.md §4, §8,
// §14 step 3): one Monitor stream on the `job` topic, open while the tab is
// visible. Each job updates its conversation's row in the cached list, so the
// running indicator comes and goes as it happens instead of at the next poll.
// Used by the Sidebar, which the root layout keeps mounted on every page.
export function useJobFeed() {
  const api = useApi();
  const queryClient = useQueryClient();

  useEffect(() => {
    let controller: AbortController | null = null;
    const refetchList = () => queryClient.invalidateQueries({ queryKey: queryKeys.conversations, exact: true });

    const open = () => {
      if (controller) return;
      const c = new AbortController();
      controller = c;
      void (async () => {
        try {
          for await (const message of streamMonitor(api, ["job"], {
            signal: c.signal,
            onOpen: () => {
              live = true;
              // Anything that started or ended while closed or dropped.
              refetchList();
            },
            onDrop: () => {
              live = false;
              // Back to the faster poll until it reconnects.
              refetchList();
            },
          })) {
            if (message.type === "job") apply(queryClient, message, refetchList);
          }
        } catch {
          // Aborted: the tab was hidden or the sidebar unmounted.
        }
      })();
    };

    const close = () => {
      controller?.abort();
      controller = null;
      live = false;
    };

    // A hidden tab holds no connection (HTTP/1.1 allows ~6 per host). Coming
    // back reconnects, and the replay brings it up to date.
    const onVisibility = () => (document.hidden ? close() : open());
    if (!document.hidden) open();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      close();
    };
  }, [api, queryClient]);
}

function apply(queryClient: QueryClient, job: MonitorJob, refetchList: () => void) {
  if (!job.conversation_id) return;
  const list = queryClient.getQueryData<ConversationSummary[]>(queryKeys.conversations);
  if (job.status === "running" && list?.some((c) => c.id === job.conversation_id)) {
    queryClient.setQueryData<ConversationSummary[]>(queryKeys.conversations, (rows) =>
      rows?.map((c) => (c.id === job.conversation_id ? { ...c, active_job_id: job.job_id } : c)),
    );
    return;
  }
  // Ended (a new title, a new order), or a conversation the list doesn't have yet.
  refetchList();
}

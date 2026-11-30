"use client";

import { useQuery } from "@tanstack/react-query";

import { listEvents, type EventOut } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// The most the box looks at per level; past this it says "at least".
export const ISSUES_LIMIT = 500;

// Warnings and errors since `since` (GET /api/events, one request per level),
// newest first. Rows with no user (a server error before auth ran) are
// included, as the Server sheet does. Home refetches it when the feed carries
// a new warning or error.
export function useIssues(since: string) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.issues(since),
    queryFn: async ({ signal }) => {
      const pages = await Promise.all(
        (["warning", "error"] as const).map((level) =>
          listEvents(api, { level, since, include_unowned: true, limit: ISSUES_LIMIT }, signal),
        ),
      );
      const events: EventOut[] = pages.flatMap((p) => p.events).sort((a, b) => b.at.localeCompare(a.at));
      return { events, capped: pages.some((p) => p.next_before !== null) };
    },
    staleTime: 0,
  });
}

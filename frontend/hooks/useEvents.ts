"use client";

import { useInfiniteQuery } from "@tanstack/react-query";

import { listEvents, type EventFilters } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

const PAGE = 100;

// The event log, newest first, a page at a time (GET /api/events). Live events
// come from the Monitor feed; this is the history under them. Rows with no user
// (a crash before auth ran) are included, as the live feed sends them to admins.
export function useEvents(filters: Omit<EventFilters, "before" | "limit" | "include_unowned">) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: queryKeys.events(filters),
    queryFn: ({ pageParam, signal }) =>
      listEvents(api, { ...filters, include_unowned: true, before: pageParam, limit: PAGE }, signal),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_before ?? undefined,
    // Fresh each time the sheet opens; live events cover the rest.
    staleTime: 0,
  });
}

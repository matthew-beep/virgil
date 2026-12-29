"use client";

import { useQuery } from "@tanstack/react-query";

import { getDiagram, listDiagrams } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// Diagrams change from outside the page (Claude Code over MCP), so both poll
// (docs/specs/Diagrams.md §8: polling first, the event stream later).

// `poll: false` for a quiet check (which refs exist, for chips in the chat):
// it loads once and refreshes when something invalidates it. Where any caller
// polls, the query polls.
export function useDiagrams({ poll = true }: { poll?: boolean } = {}) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.diagrams,
    queryFn: ({ signal }) => listDiagrams(api, signal),
    refetchInterval: poll ? 4000 : false,
  });
}

export function useDiagram(ref: string) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.diagram(ref),
    queryFn: ({ signal }) => getDiagram(api, ref, signal),
    refetchInterval: 1500,
  });
}

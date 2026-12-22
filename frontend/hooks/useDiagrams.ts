"use client";

import { useQuery } from "@tanstack/react-query";

import { getDiagram, listDiagrams } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// Diagrams change from outside the page (Claude Code over MCP), so both poll
// (docs/specs/Diagrams.md §8: polling first, the event stream later).

export function useDiagrams() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.diagrams,
    queryFn: ({ signal }) => listDiagrams(api, signal),
    refetchInterval: 4000,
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

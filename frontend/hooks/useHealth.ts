"use client";

import { useQuery } from "@tanstack/react-query";

import { getHealth } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

const POLL_MS = 15_000;

// Backend + dependency status, polled. TanStack pauses polling while the tab is in
// the background and refetches when it's focused again.
export function useHealth() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: ({ signal }) => getHealth(api, signal),
    refetchInterval: POLL_MS,
    // A failed check is the answer ("backend down"), not something to retry.
    retry: false,
  });
}

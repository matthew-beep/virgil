"use client";

import { useQuery } from "@tanstack/react-query";

import { ApiError, getConversation } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// One conversation and its saved messages. `id` null = nothing to load (a blank
// chat, or one whose messages are already on screen).
export function useConversation(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.conversation(id ?? ""),
    queryFn: ({ signal }) => getConversation(api, id!, signal),
    enabled: id !== null,
    // 404 (not found, or not yours) won't change on retry.
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
  });
}

"use client";

import { useQuery } from "@tanstack/react-query";

import { listConversations } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// The sidebar list, most recently active first. useChat refetches it when a
// conversation is created and when each reply's stream closes (new order, titles).
export function useConversations() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.conversations,
    queryFn: ({ signal }) => listConversations(api, signal),
  });
}

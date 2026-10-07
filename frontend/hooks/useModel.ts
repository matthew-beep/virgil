"use client";

import { useQuery } from "@tanstack/react-query";

import { getModel } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// What llama-server is serving. Changes only when it's restarted, so it's
// considered fresh for a minute rather than refetched on every focus.
export function useModel() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.model,
    queryFn: ({ signal }) => getModel(api, signal),
    staleTime: 60_000,
  });
}

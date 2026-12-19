"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { createApiToken, listApiTokens, revokeApiToken } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// The user's active API tokens, for Settings (docs/specs/"MCP Server.md" §6).
export function useApiTokens() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.apiTokens,
    queryFn: ({ signal }) => listApiTokens(api, signal),
  });
}

// Make a token, or regenerate one: the backend revokes any active token with
// the same name. The result holds the token itself, which is never shown again,
// so the caller keeps it on screen until the user is done with it.
export function useCreateApiToken() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => createApiToken(api, name),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.apiTokens }),
  });
}

export function useRevokeApiToken() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => revokeApiToken(api, id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.apiTokens }),
  });
}

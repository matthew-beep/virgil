"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { deleteConversation } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// Delete a conversation. On success its cached messages are dropped and the
// sidebar list refetches. Fails with ApiError 409 while a reply is running in
// it, and 404 if it's already gone. Navigating away from a deleted
// conversation is the caller's job (navigation stays in components).
export function useDeleteConversation() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => deleteConversation(api, id),
    onSuccess: (_, id) => {
      queryClient.removeQueries({ queryKey: queryKeys.conversation(id), exact: true });
      queryClient.invalidateQueries({ queryKey: queryKeys.conversations, exact: true });
    },
  });
}

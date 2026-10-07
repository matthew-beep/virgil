import type { ApiClient } from "./client";
import type { ConversationDetail, ConversationSummary } from "./index";

// Most recently active first. No trailing slash — /api/conversations/ redirects.
export function listConversations(api: ApiClient, signal?: AbortSignal): Promise<ConversationSummary[]> {
  return api.json<ConversationSummary[]>("/api/conversations", { signal });
}

// Throws ApiError 404 if it doesn't exist or isn't yours.
export function getConversation(api: ApiClient, id: string, signal?: AbortSignal): Promise<ConversationDetail> {
  return api.json<ConversationDetail>(`/api/conversations/${encodeURIComponent(id)}`, { signal });
}

export function deleteConversation(api: ApiClient, id: string): Promise<void> {
  return api.send(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
}

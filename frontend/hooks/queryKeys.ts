// Every TanStack Query key, in one place — invalidating "conversations" refetches
// the list and every cached conversation under it.
export const queryKeys = {
  health: ["health"] as const,
  model: ["model"] as const,
  conversations: ["conversations"] as const,
  conversation: (id: string) => ["conversations", id] as const,
  // The Server sheet's event list, one cache entry per filter set.
  events: (filters: object) => ["events", filters] as const,
  turns: ["turns"] as const,
  // One conversation's turns, for the Details panel.
  conversationTurns: (conversationId: string) => ["turns", "conversation", conversationId] as const,
  // Home's issues box: warnings and errors since a time.
  issues: (since: string) => ["events", "issues", since] as const,
  timeline: (jobId: string) => ["turns", jobId, "timeline"] as const,
};

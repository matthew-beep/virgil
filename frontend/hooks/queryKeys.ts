// Every TanStack Query key, in one place — invalidating "conversations" refetches
// the list and every cached conversation under it.
export const queryKeys = {
  health: ["health"] as const,
  model: ["model"] as const,
  conversations: ["conversations"] as const,
  conversation: (id: string) => ["conversations", id] as const,
  turns: ["turns"] as const,
  // One conversation's turns, for the Details panel.
  conversationTurns: (conversationId: string) => ["turns", "conversation", conversationId] as const,
  // Home's issues box: warnings and errors since a time.
  issues: (since: string) => ["events", "issues", since] as const,
  timeline: (jobId: string) => ["turns", jobId, "timeline"] as const,
  apiTokens: ["apiTokens"] as const,
  projects: ["projects"] as const,
  tasks: ["tasks"] as const,
  taskList: (filters: object) => ["tasks", "list", filters] as const,
  taskDetail: (ref: string) => ["tasks", "detail", ref] as const,
  diagrams: ["diagrams"] as const,
  diagram: (ref: string) => ["diagrams", ref] as const,
};

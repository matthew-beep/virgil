// Every TanStack Query key, in one place — invalidating "conversations" refetches
// the list and every cached conversation under it.
export const queryKeys = {
  health: ["health"] as const,
  model: ["model"] as const,
  conversations: ["conversations"] as const,
  conversation: (id: string) => ["conversations", id] as const,
};

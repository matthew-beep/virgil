"use client";

import { useParams } from "next/navigation";

// The conversation the URL points at: "new" on /c/new, its id on /c/{id}, null
// on pages outside /c. Lowercased, because the server returns ids lowercase and
// everything compares against those: /c/3F2A… must match "3f2a…".
export function useActiveConversationId(): string | null {
  const { id } = useParams<{ id?: string }>();
  return id?.toLowerCase() ?? null;
}

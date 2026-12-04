"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback } from "react";

import { useSeeWhileOpen } from "@/hooks/useTurns";

import TurnDetails from "./TurnDetails";

// Opens Details on the page it's on, so Back closes it: `?conv={id}` for a
// conversation, `?turn={id}` for one turn (shown in its conversation, unfolded).
// Reads the URL, so its parent wraps it in <Suspense> (Next's rule for useSearchParams).
export default function TurnDetailsHost() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const conv = params.get("conv");
  const turn = params.get("turn");
  const close = useCallback(() => router.replace(pathname, { scroll: false }), [router, pathname]);
  // Opening Details sees what it shows: the whole conversation, or the lone turn.
  useSeeWhileOpen(conv ? { conversationId: conv } : turn ? { jobId: turn } : null);
  if (!conv && !turn) return null;
  return <TurnDetails key={`${conv}:${turn}`} conversationId={conv} jobId={turn} onClose={close} />;
}

// The URL that opens Details over `path`: a conversation's, or a lone turn's
// (one whose conversation was deleted, or an errand without one).
export function detailsHref(path: string, open: { conversationId: string } | { jobId: string }): string {
  return "conversationId" in open
    ? `${path}?conv=${encodeURIComponent(open.conversationId)}`
    : `${path}?turn=${encodeURIComponent(open.jobId)}`;
}

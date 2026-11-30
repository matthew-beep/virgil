"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback } from "react";

import TurnDetails from "./TurnDetails";

// Opens Details for `?turn={id}` on the page it's on, so Back closes it. Reads
// the URL, so its parent wraps it in <Suspense> (Next's rule for useSearchParams).
export default function TurnDetailsHost() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const turn = params.get("turn");
  const close = useCallback(() => router.replace(pathname, { scroll: false }), [router, pathname]);
  return turn ? <TurnDetails key={turn} jobId={turn} onClose={close} /> : null;
}

// The URL that opens a turn's Details over `path`.
export function detailsHref(path: string, jobId: string): string {
  return `${path}?turn=${encodeURIComponent(jobId)}`;
}

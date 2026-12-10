"use client";

import { useEffect, useState } from "react";

import type { TurnStep } from "@/hooks/useChat";
import type { DoneEvent } from "@/lib/api";

import ReplyDetails from "./ReplyDetails";

// Actions under one message: Copy, and for a reply with stats the details key
// beside it. `role` sets the side it sits on and, later, which actions it
// offers (edit for yours, regenerate for Virgil's).
export default function MessageToolbar({
  role,
  text,
  stats,
  steps,
}: {
  role: "user" | "assistant";
  text: string;
  stats?: DoneEvent;
  steps?: TurnStep[];
}) {
  const [copied, setCopied] = useState(false);
  // Kept in view while the details are open: focus has moved into the popover.
  const [detailsOpen, setDetailsOpen] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);

  return (
    // data-role, not a class: `.user` and `.assistant` already style the messages.
    <div className={`msg-toolbar${detailsOpen ? " pinned" : ""}`} data-role={role}>
      <button
        type="button"
        className="msg-action"
        aria-label={copied ? "Copied" : "Copy"}
        title={copied ? "Copied" : "Copy"}
        onClick={() => copyText(text).then((ok) => ok && setCopied(true))}
      >
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          {copied ? (
            <path d="M5 12l5 5L20 7" />
          ) : (
            <>
              <rect x="9" y="9" width="11" height="11" rx="2" />
              <path d="M5 15V5a2 2 0 0 1 2-2h10" />
            </>
          )}
        </svg>
      </button>
      {stats && <ReplyDetails stats={stats} steps={steps ?? []} open={detailsOpen} onOpenChange={setDetailsOpen} />}
    </div>
  );
}

// navigator.clipboard only exists on https or localhost. Over plain http on the
// LAN it's undefined, so fall back to a hidden textarea and execCommand.
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const el = document.createElement("textarea");
    el.value = text;
    el.setAttribute("readonly", "");
    el.style.position = "fixed";
    el.style.opacity = "0";
    document.body.append(el);
    el.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {}
    el.remove();
    return ok;
  }
}

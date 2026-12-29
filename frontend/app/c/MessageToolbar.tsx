"use client";

import { useState } from "react";

import type { TurnStep } from "@/hooks/useChat";
import type { DoneEvent } from "@/lib/api";

import CopyButton from "@/components/ui/CopyButton";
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
  // Kept in view while the details are open: focus has moved into the popover.
  const [detailsOpen, setDetailsOpen] = useState(false);

  return (
    // data-role, not a class: `.user` and `.assistant` already style the messages.
    <div className={`msg-toolbar${detailsOpen ? " pinned" : ""}`} data-role={role}>
      <CopyButton text={text} iconOnly unstyled className="msg-action" />
      {stats && <ReplyDetails stats={stats} steps={steps ?? []} open={detailsOpen} onOpenChange={setDetailsOpen} />}
    </div>
  );
}

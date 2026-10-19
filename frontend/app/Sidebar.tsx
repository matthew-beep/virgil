"use client";

// Sidebar card from "Virgil Chat Variations" (2a/2c). Only Dashboard and Chat
// exist so far; the rest of the nav is visual only.

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";
import { useConversations } from "@/hooks/useConversations";
import { useDeleteConversation } from "@/hooks/useDeleteConversation";
import { useModel } from "@/hooks/useModel";
import { ApiError, type ConversationSummary } from "@/lib/api";

import { Menu, MenuContent, MenuItem, MenuTrigger } from "./Menu";
import { Popover, PopoverClose, PopoverContent, PopoverDescription, PopoverTitle } from "./Popover";
import ThemeSwitcher from "./ThemeSwitcher";

// `match` decides which item is highlighted for the current path.
const NAV: { icon: string; label: string; href?: string; match?: (path: string) => boolean }[] = [
  { icon: "◔", label: "Dashboard", href: "/", match: (p) => p === "/" },
  { icon: "✳", label: "Chat", href: "/c/new", match: (p) => p.startsWith("/c/") },
  { icon: "▤", label: "Documents" },
  { icon: "◎", label: "Research" },
  { icon: "▦", label: "Files" },
];

export default function Sidebar() {
  const pathname = usePathname();
  const activeId = useActiveConversationId();
  const conversations = useConversations().data ?? [];
  // Green once the backend reports a model name — proof llama-server is up.
  const model = useModel().data?.name ?? undefined;

  return (
    <aside className="sidebar">
      <div className="sb-head">
        <span className="wordmark">Virgil</span>
      </div>

      <div className="sb-new">
        <Link href="/c/new" className="sb-new-btn">
          <span className="sb-plus">+</span>New chat
        </Link>
      </div>

      <nav className="sb-nav">
        {NAV.map((n) => {
          const active = n.match?.(pathname) ?? false;
          const props = {
            className: active ? "sb-item active" : "sb-item",
            "aria-current": active ? ("page" as const) : undefined,
          };
          const body = (
            <>
              <span className="sb-icon">{n.icon}</span>
              {n.label}
            </>
          );
          return n.href ? (
            <Link key={n.label} href={n.href} {...props}>
              {body}
            </Link>
          ) : (
            <div key={n.label} {...props}>
              {body}
            </div>
          );
        })}
      </nav>

      <div className="sb-convs">
        {groupByDay(conversations).map(([label, items]) => (
          <div key={label}>
            <div className="sb-group">{label}</div>
            {items.map((c) => (
              <ConversationRow key={c.id} conversation={c} active={c.id === activeId} />
            ))}
          </div>
        ))}
      </div>

      <ThemeSwitcher model={model} />
    </aside>
  );
}

// One conversation in the list: the link, and a ⋮ menu (shown on hover or
// focus) whose Delete opens a confirmation next to the row.
function ConversationRow({ conversation: c, active }: { conversation: ConversationSummary; active: boolean }) {
  const router = useRouter();
  const rowRef = useRef<HTMLDivElement>(null);
  const [confirming, setConfirming] = useState(false);
  const remove = useDeleteConversation();

  function confirmDelete() {
    remove.mutate(c.id, {
      onSuccess: () => {
        setConfirming(false);
        if (active) router.replace("/c/new");
      },
    });
  }

  const busy = remove.error instanceof ApiError && remove.error.status === 409;

  return (
    <div ref={rowRef} className={active ? "sb-conv-row active" : "sb-conv-row"}>
      <Link
        href={`/c/${c.id}`}
        className="sb-conv"
        aria-current={active ? "page" : undefined}
        title={c.title ?? undefined}
      >
        {c.title || "Untitled"}
      </Link>

      <Menu>
        <MenuTrigger className="sb-conv-more" aria-label="Conversation options">
          ⋮
        </MenuTrigger>
        {/* Under the row, right edges lined up — same spot as the confirmation. */}
        <MenuContent anchor={rowRef}>
          <MenuItem
            tone="danger"
            // Defer so the menu finishes closing before the confirmation opens —
            // otherwise the dismiss can wipe the popover in the same click.
            onClick={() => queueMicrotask(() => setConfirming(true))}
          >
            Delete
          </MenuItem>
        </MenuContent>
      </Menu>

      <Popover
        open={confirming}
        onOpenChange={(open) => {
          setConfirming(open);
          if (!open) remove.reset();
        }}
      >
        {/* Under the row, right edges lined up. */}
        <PopoverContent anchor={rowRef} side="bottom" align="end" sideOffset={4}>
          <PopoverTitle>Delete this conversation?</PopoverTitle>
          <PopoverDescription>
            {busy
              ? "A reply is still running in it. Stop it first."
              : remove.error
                ? "Couldn't delete it. Try again."
                : "Its messages are deleted too. This can't be undone."}
          </PopoverDescription>
          <div className="popover-actions">
            <PopoverClose className="btn">Cancel</PopoverClose>
            <button type="button" className="btn danger" onClick={confirmDelete} disabled={remove.isPending || busy}>
              Delete
            </button>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  );
}

// Today / Yesterday / Earlier, by last activity. The list arrives newest first,
// so groups come out in order.
function groupByDay(conversations: ConversationSummary[]): [string, ConversationSummary[]][] {
  const startOfToday = new Date();
  startOfToday.setHours(0, 0, 0, 0);
  const startOfYesterday = new Date(startOfToday);
  startOfYesterday.setDate(startOfYesterday.getDate() - 1);

  const groups = new Map<string, ConversationSummary[]>();
  for (const c of conversations) {
    const updated = new Date(c.updated_at);
    const label = updated >= startOfToday ? "Today" : updated >= startOfYesterday ? "Yesterday" : "Earlier";
    groups.set(label, [...(groups.get(label) ?? []), c]);
  }
  return [...groups];
}

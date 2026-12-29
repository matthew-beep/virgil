"use client";

// The sidebar: side glass with one raised key that slides to the active link, and a
// flat hover wash that follows the pointer. See "docs/specs/Paper and Key.md".

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";
import { useConversations } from "@/hooks/useConversations";
import { useDeleteConversation } from "@/hooks/useDeleteConversation";
import { useJobFeed } from "@/hooks/useJobFeed";
import { ApiError, type ConversationSummary } from "@/lib/api";

import { formatWhen } from "@/lib/format/formatWhen";
import Button from "../ui/Button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "../ui/Menu";
import { Popover, PopoverClose, PopoverContent, PopoverDescription, PopoverTitle } from "../ui/Popover";
import AccountCard from "./AccountCard";
import { useAppearance } from "./Appearance";

const CONVERSATION_ICON = "M4 5h16v11H9l-5 4z";

const NAV: { icon: string; label: string; href: string }[] = [
  { icon: "M4 11l8-7 8 7v9H4zM10 20v-6h4v6", label: "Home", href: "/" },
  { icon: "M12 5v14M5 12h14", label: "New chat", href: "/c/new" },
  { icon: "M4 6.5l1.8 1.8L9 5M4 12.5l1.8 1.8L9 11M4 18.5l1.8 1.8L9 17M12.5 7H20M12.5 13H20M12.5 19H20", label: "Tasks", href: "/tasks" },
  { icon: "M3 6h6l2 2.5h10V19H3z", label: "Projects", href: "/projects" },
  { icon: "M3 4h7v5H3zM14 15h7v5h-7zM6.5 9v8.5H14", label: "Diagrams", href: "/diagrams" },
  { icon: "M8.5 7L3.5 12l5 5M15.5 7l5 5-5 5", label: "Playground", href: "/playground" },
  {
    icon: "M12 3l7.8 4.5v9L12 21l-7.8-4.5v-9zM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
    label: "Settings",
    href: "/settings",
  },
];

export default function Sidebar() {
  const pathname = usePathname();
  const activeId = useActiveConversationId();
  const conversations = useConversations().data;
  // Keeps each row's running indicator current as replies start and end.
  useJobFeed();
  const { sidebarCollapsed: collapsed, setSidebarCollapsed } = useAppearance();

  const railRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const keyRef = useRef<HTMLSpanElement>(null);
  const washRef = useRef<HTMLSpanElement>(null);

  // The active link changed, or the list moved it (a reply bumps its conversation
  // to the top). Before paint, so the key is never drawn in the old spot.
  useLayoutEffect(() => {
    placeKey(railRef.current!, listRef.current!, keyRef.current!, true, collapsed);
  }, [pathname, activeId, conversations, collapsed]);

  // Scrolling and resizing move the link under the key: follow it without sliding.
  useEffect(() => {
    const rail = railRef.current!;
    const list = listRef.current!;
    const follow = () => {
      placeKey(rail, list, keyRef.current!, false, collapsed);
      washRef.current!.style.opacity = "0";
    };
    list.addEventListener("scroll", follow, { passive: true });
    const resize = new ResizeObserver(follow);
    resize.observe(rail);
    return () => {
      list.removeEventListener("scroll", follow);
      resize.disconnect();
    };
  }, [collapsed]);

  // The wash goes to whichever row the pointer is on, except the one under the key.
  function moveWash(e: React.PointerEvent) {
    if (e.pointerType === "touch") return;
    const wash = washRef.current!;
    const row = (e.target as Element).closest<HTMLElement>("[data-row]");
    if (!row || row.querySelector('[aria-current="page"]') || row.getAttribute("aria-current") === "page") {
      wash.style.opacity = "0";
      return;
    }
    place(railRef.current!, listRef.current!, wash, row, wash.style.opacity === "1");
  }

  return (
    <aside className="sidebar" aria-label="Navigation">
      <div className="sb-head">
        <span className="wordmark">Virgil</span>
        <button
          type="button"
          className="sb-toggle"
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          onClick={() => setSidebarCollapsed(!collapsed)}
        >
          <svg width="17" height="17" viewBox="0 0 24 24" className="sb-icon" aria-hidden="true">
            <rect x="3.5" y="4.5" width="17" height="15" rx="3" />
            <path d="M9.5 4.5v15" />
          </svg>
        </button>
      </div>

      <div
        ref={railRef}
        className="sb-rail"
        onPointerOver={moveWash}
        onPointerLeave={() => (washRef.current!.style.opacity = "0")}
      >
        <span ref={washRef} className="sb-wash" aria-hidden="true" />
        <span ref={keyRef} className="sb-key" aria-hidden="true" />

        <nav className="sb-nav">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              className="sb-item"
              data-row
              title={collapsed ? n.label : undefined}
              aria-current={pathname === n.href ? "page" : undefined}
            >
              <svg width="17" height="17" viewBox="0 0 24 24" className="sb-icon" aria-hidden="true">
                <path d={n.icon} />
              </svg>
              <span className="sb-label">{n.label}</span>
            </Link>
          ))}
        </nav>

        <div ref={listRef} className="sb-convs">
          {!!conversations?.length && <div className="sb-group">Conversations</div>}
          {conversations?.map((c) => (
            <ConversationRow key={c.id} conversation={c} active={c.id === activeId} />
          ))}
        </div>
      </div>

      <AccountCard />
    </aside>
  );
}

// Put the key on the rail's active link. place() also moves the hover wash. A link inside the scrolling list can be
// partly or fully out of view, so the key is clipped to the list's edges there;
// otherwise it would ride up over Home and New chat. The clip leaves room for the
// key's shadow on any side that isn't cut.
function placeKey(rail: HTMLElement, list: HTMLElement, key: HTMLElement, slide: boolean, collapsed: boolean) {
  const target = rail.querySelector('[aria-current="page"]');
  // Collapsed, the list is hidden, so a conversation has no row to sit on.
  if (!target || (collapsed && list.contains(target))) {
    key.style.opacity = "0";
    return;
  }
  place(rail, list, key, target, slide);
}

function place(rail: HTMLElement, list: HTMLElement, key: HTMLElement, target: Element, slide: boolean) {
  const box = target.getBoundingClientRect();
  const view = list.getBoundingClientRect();
  const inList = list.contains(target);
  const above = inList ? view.top - box.top : 0;
  const below = inList ? box.bottom - view.bottom : 0;
  const SHADOW = 24;

  // Appearing for the first time isn't a move, so it doesn't slide in from the top.
  key.style.transition = slide && key.style.opacity === "1" ? "" : "none";
  key.style.transform = `translateY(${box.top - rail.getBoundingClientRect().top}px)`;
  key.style.height = `${box.height}px`;
  key.style.clipPath = `inset(${above > 0 ? above : -SHADOW}px ${-SHADOW}px ${below > 0 ? below : -SHADOW}px)`;
  key.style.opacity = "1";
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
  // The open conversation is being seen; its count catches up on the next refetch.
  const fresh = active ? 0 : c.unseen;

  return (
    <div ref={rowRef} data-row className={active ? "sb-conv-row active" : "sb-conv-row"}>
      <Link
        href={`/c/${c.id}`}
        className="sb-conv"
        aria-current={active ? "page" : undefined}
        title={c.title ?? undefined}
      >
        <svg width="15" height="15" viewBox="0 0 24 24" className="sb-icon" aria-hidden="true">
          <path d={CONVERSATION_ICON} />
        </svg>
        <span className={fresh ? "sb-conv-title fresh" : "sb-conv-title"}>{c.title || "Untitled"}</span>
        {c.active_job_id ? (
          // A reply is running here: the trace's pulse in place of the time.
          <span className="sb-when" role="img" aria-label="Reply running" title="Reply running">
            <span className="trace-pulse small" />
          </span>
        ) : (
          <span className="sb-when">
            {fresh > 0 && (
              // Finished since you looked (Monitor §13.1): a dot by the time.
              <span className="sb-fresh" role="img" aria-label={fresh === 1 ? "1 new reply" : `${fresh} new replies`} />
            )}
            {formatWhen(c.updated_at)}
          </span>
        )}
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
            <Button variant="danger" onClick={confirmDelete} disabled={remove.isPending || busy}>
              Delete
            </Button>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  );
}

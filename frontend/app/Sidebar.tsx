"use client";

// The "Paper & Key" sidebar: flat on the desk, with one raised key that slides to
// the active link. See "docs/specs/Virgil Hub Style Guide.md".

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";
import { useConversations } from "@/hooks/useConversations";
import { useDeleteConversation } from "@/hooks/useDeleteConversation";
import { useModel } from "@/hooks/useModel";
import { ApiError, type ConversationSummary } from "@/lib/api";

import { Menu, MenuContent, MenuItem, MenuTrigger } from "./Menu";
import { Popover, PopoverClose, PopoverContent, PopoverDescription, PopoverTitle } from "./Popover";
import ThemeSwitcher from "./ThemeSwitcher";

const NAV: { icon: string; label: string; href: string }[] = [
  { icon: "M4 11l8-7 8 7v9H4z", label: "Home", href: "/" },
  { icon: "M12 5v14M5 12h14", label: "New chat", href: "/c/new" },
];

export default function Sidebar() {
  const pathname = usePathname();
  const activeId = useActiveConversationId();
  const conversations = useConversations().data;
  // Green once the backend reports a model name — proof llama-server is up.
  const model = useModel().data?.name ?? undefined;

  const railRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const keyRef = useRef<HTMLSpanElement>(null);

  // The active link changed, or the list moved it (a reply bumps its conversation
  // to the top). Before paint, so the key is never drawn in the old spot.
  useLayoutEffect(() => {
    placeKey(railRef.current!, listRef.current!, keyRef.current!, true);
  }, [pathname, activeId, conversations]);

  // Scrolling and resizing move the link under the key: follow it without sliding.
  useEffect(() => {
    const rail = railRef.current!;
    const list = listRef.current!;
    const follow = () => placeKey(rail, list, keyRef.current!, false);
    list.addEventListener("scroll", follow, { passive: true });
    const resize = new ResizeObserver(follow);
    resize.observe(rail);
    return () => {
      list.removeEventListener("scroll", follow);
      resize.disconnect();
    };
  }, []);

  return (
    <aside className="sidebar" aria-label="Navigation">
      <div className="sb-head">
        <svg width="18" height="18" viewBox="0 0 24 24" className="sb-icon" aria-hidden="true">
          <rect x="3.5" y="4.5" width="17" height="15" rx="3" />
          <path d="M9.5 4.5v15" />
        </svg>
        <span className="wordmark">Virgil</span>
      </div>

      <div ref={railRef} className="sb-rail">
        <span ref={keyRef} className="sb-key" aria-hidden="true" />

        <nav className="sb-nav">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              className="sb-item"
              aria-current={pathname === n.href ? "page" : undefined}
            >
              <svg width="18" height="18" viewBox="0 0 24 24" className="sb-icon" aria-hidden="true">
                <path d={n.icon} />
              </svg>
              {n.label}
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

      <ThemeSwitcher model={model} />
    </aside>
  );
}

// Put the key on the rail's active link. A link inside the scrolling list can be
// partly or fully out of view, so the key is clipped to the list's edges there;
// otherwise it would ride up over Home and New chat. The clip leaves room for the
// key's shadow on any side that isn't cut.
function placeKey(rail: HTMLElement, list: HTMLElement, key: HTMLElement, slide: boolean) {
  const target = rail.querySelector('[aria-current="page"]');
  if (!target) {
    key.style.opacity = "0";
    return;
  }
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

  return (
    <div ref={rowRef} className={active ? "sb-conv-row active" : "sb-conv-row"}>
      <Link
        href={`/c/${c.id}`}
        className="sb-conv"
        aria-current={active ? "page" : undefined}
        title={c.title ?? undefined}
      >
        <span className="sb-glyph" aria-hidden="true">
          ·
        </span>
        <span className="sb-conv-title">{c.title || "Untitled"}</span>
        <span className="sb-when">{formatWhen(c.updated_at)}</span>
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

// The time for something from today, otherwise the date. Local to this browser.
function formatWhen(iso: string): string {
  const date = new Date(iso);
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false })
    : date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

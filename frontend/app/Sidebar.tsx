"use client";

// Sidebar card from "Virgil Chat Variations" (2a/2c). Nav is visual only for now —
// Chat is the only view that exists.

import Link from "next/link";

import { useActiveConversationId } from "@/hooks/useActiveConversationId";
import { useConversations } from "@/hooks/useConversations";
import { useModel } from "@/hooks/useModel";
import type { ConversationSummary } from "@/lib/api";

const NAV = [
  { icon: "◔", label: "Dashboard" },
  { icon: "✳", label: "Chat", active: true },
  { icon: "▤", label: "Documents" },
  { icon: "◎", label: "Research" },
  { icon: "▦", label: "Files" },
];

export default function Sidebar() {
  const activeId = useActiveConversationId();
  const conversations = useConversations().data ?? [];
  // Green once the backend reports a model name — proof llama-server is up.
  const model = useModel().data?.name ?? undefined;

  return (
    <aside className="card sidebar">
      <div className="sb-head">
        <span className="mark">V</span>
        <span className="wordmark">Virgil</span>
        <span className="sb-kbd">⌘K</span>
      </div>

      <div className="sb-new">
        <Link href="/c/new" className="sb-new-btn">
          <span className="sb-plus">+</span>New chat
        </Link>
      </div>

      <nav className="sb-nav">
        {NAV.map((n) => (
          <div key={n.label} className={n.active ? "sb-item active" : "sb-item"} aria-current={n.active ? "page" : undefined}>
            <span className="sb-icon">{n.icon}</span>
            {n.label}
          </div>
        ))}
      </nav>

      <div className="sb-convs">
        {groupByDay(conversations).map(([label, items]) => (
          <div key={label}>
            <div className="sb-group">{label}</div>
            {items.map((c) => (
              <Link
                key={c.id}
                href={`/c/${c.id}`}
                className={c.id === activeId ? "sb-conv active" : "sb-conv"}
                aria-current={c.id === activeId ? "page" : undefined}
                title={c.title ?? undefined}
              >
                {c.title || "Untitled"}
              </Link>
            ))}
          </div>
        ))}
      </div>

      <div className="sb-foot">
        <span className={model ? "sb-dot ok" : "sb-dot"} />
        homelab
        {model && (
          <span className="sb-model" title={model}>
            {model}
          </span>
        )}
      </div>
    </aside>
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

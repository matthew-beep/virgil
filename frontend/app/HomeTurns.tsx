"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import Link from "next/link";
import { useId } from "react";

import { useConversations } from "@/hooks/useConversations";
import { useMarkSeen } from "@/hooks/useTurns";
import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import type { Turn } from "@/lib/api";

import { formatWhen } from "./formatWhen";
import KindIcon, { agentIcon, type Icon } from "./jobs/KindIcon";
import { askedYou } from "./jobs/StageBar";
import { detailsHref } from "./jobs/TurnDetailsHost";
import { turnDid, turnFailures } from "./jobs/whatItDid";
import { liveLabel } from "./liveLabel";
import Rise from "./Rise";

// Conversations shown; the Server sheet's Turns tab has every turn.
const SHOWN = 6;
// A row's marks: its last few turns, oldest to newest.
const PIPS = 5;

// One conversation's turns, newest first. A turn with no conversation (deleted,
// or an errand) is a group of its own.
type Group = { key: string; conversationId: string | null; turns: Turn[] };

// Home's list (canvas board G11, docs/specs/Monitor.md §13.1): one row per
// conversation, the one with the newest turn first, each one line: an icon for
// what its latest turn did, coloured by how it went, the title, a tag. Hovering
// the details key says what the turn did, with a mark per recent turn. The row opens the
// conversation; the details key at its end opens all its turns in the panel.
export default function HomeTurns({ query, feed }: { query: UseQueryResult<Turn[]>; feed: MonitorFeed }) {
  const groups = group(query.data ?? []);
  const shown = groups.slice(0, SHOWN);
  const running = groups.filter((g) => g.turns.some((t) => t.status === "running")).length;
  const turns = shown.reduce((n, g) => n + g.turns.length, 0);
  // Conversations with a turn that finished since you looked (Monitor §13.1).
  const fresh = groups.filter((g) => g.turns.some((t) => !t.seen)).length;
  const markSeen = useMarkSeen();
  return (
    <section className="section home-turns" aria-labelledby="turns">
      <div className="section-head">
        <h2 className="section-title" id="turns">
          Latest
        </h2>
        <span className="home-turns-side">
          <span className="status-line">
            {running ? `${running} RUNNING` : shown.length ? `${count(shown.length, "CONVERSATION")} · ${count(turns, "TURN")}` : ""}
            {fresh ? ` · ${fresh} NEW` : ""}
          </span>
          {fresh > 0 && (
            <button type="button" className="home-turns-seen" onClick={() => markSeen({ all: true })}>
              Mark all seen
            </button>
          )}
        </span>
      </div>
      <Rise className="card home-turns-card">
        {query.isPending ? (
          <p className="server-empty">Loading turns…</p>
        ) : query.isError ? (
          <p className="server-empty">Couldn&apos;t load turns: {query.error.message}</p>
        ) : shown.length ? (
          <ol className="home-turn-list">
            {shown.map((g) => (
              <li key={g.key}>
                <Row group={g} feed={feed} />
              </li>
            ))}
          </ol>
        ) : (
          <p className="server-empty">No turns yet.</p>
        )}
      </Rise>
    </section>
  );
}

function Row({ group, feed }: { group: Group; feed: MonitorFeed }) {
  const latest = group.turns[0];
  const title = useConversations().data?.find((c) => c.id === group.conversationId)?.title ?? latest.conversation_title;
  const running = group.turns.find((t) => t.status === "running");
  const live = running ? feed.running.find((j) => j.job_id === running.job_id) : undefined;
  const failed = group.turns.reduce((n, t) => n + turnFailures(t), 0);

  const name = title ?? (running ? "New conversation" : group.conversationId ? latest.question ?? "Untitled" : "Deleted conversation");
  const tag = running
    ? { text: "Running", tone: "virgil", hint: "A turn is running now" }
    : latest.status === "error"
      ? { text: "Failed", tone: "attention", hint: "The latest turn failed" }
      : latest.status === "cancelled"
        ? { text: "Stopped", tone: "", hint: "The latest turn was stopped" }
        : failed
          ? // It finished anyway: noted, not alarming (Monitor §13.1).
            { text: `${failed} ✕`, tone: "attention", hint: `${failed === 1 ? "1 call" : `${failed} calls`} failed; it carried on and finished` }
          : askedYou(latest.stages)
            ? { text: "Asked you", tone: "virgil", hint: "Virgil asked you a question" }
            : null;
  const did = running ? (live ? liveLabel(live.steps, live.status) : "Starting…") : turnDid(latest);
  const lead = group.turns.length > 1 ? `${group.turns.length} turns · latest: ` : "";
  const tone = running ? "live" : latest.status === "error" ? "attention" : failed ? "carried" : group.conversationId ? "done" : "";
  const tipId = useId();
  const icon = turnIcon(latest);
  // Turns that finished since you looked; opening the row sees them.
  const fresh = group.turns.filter((t) => !t.seen).length;

  const href = group.conversationId ? `/c/${group.conversationId}` : `/jobs/${latest.job_id}`;
  const details = detailsHref("/", group.conversationId ? { conversationId: group.conversationId } : { jobId: latest.job_id });
  return (
    <div className="home-turn">
      <Link className="home-turn-open" href={href} aria-label={`${group.conversationId ? "Open the conversation" : "Open the turn"}: ${name}`} aria-describedby={tipId}>
        <span className={`home-turn-icon has-hint ${tone}`}>
          <KindIcon icon={icon} size={13} />
          <span className="home-turn-hint" aria-hidden="true">
            {ICON_SAYS[icon]} · {TONE_SAYS[tone]}
          </span>
        </span>
        <span className="home-turn-title">
          <span className={`home-turn-name${title ? "" : " untitled"}${running ? " live" : ""}${fresh ? " fresh" : ""}`}>{name}</span>
          {tag && (
            <span className={`pill small has-hint ${tag.tone}`}>
              {tag.text}
              <span className="home-turn-hint" aria-hidden="true">
                {tag.hint}
              </span>
            </span>
          )}
        </span>
        <span className="home-turn-when meta">
          {fresh > 0 && (
            <span className="home-turn-fresh has-hint">
              <span className="visually-hidden">{fresh === 1 ? "1 new turn" : `${fresh} new turns`}</span>
              <span className="home-turn-hint" aria-hidden="true">
                {fresh === 1 ? "1 turn" : `${fresh} turns`} finished since you looked
              </span>
            </span>
          )}
          <time dateTime={latest.created_at}>{formatWhen(latest.created_at)}</time>
        </span>
      </Link>
      <Link className="btn home-turn-details" href={details} scroll={false} aria-label={`Details for ${name}`} aria-describedby={tipId}>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="3" y="4" width="18" height="16" rx="3" />
          <path d="M14 4v16M17 9h1M17 12h1" />
        </svg>
      </Link>
      {/* What the latest turn did: shown while the Details key is hovered or focused. */}
      <span className="home-turn-tip" id={tipId} role="tooltip">
        <span className="home-turn-tip-did">
          {lead}
          {did}
        </span>
        <span className="home-turn-tip-pips" aria-hidden="true">
          {group.turns
            .slice(0, PIPS)
            .reverse()
            .map((t) => (
              <span key={t.job_id} className={`home-turn-pip ${pipTone(t, group.conversationId)}`} />
            ))}
        </span>
      </span>
    </div>
  );
}

// What a row's icon and its colour mean, for the hint on hovering the icon.
const ICON_SAYS: Record<Icon, string> = {
  agent: "Web agent",
  repo: "GitHub agent",
  services: "Services agent",
  ask: "Asked you a question",
  reply: "Answered directly",
  decision: "Decided",
  llm: "Model step",
  tool: "Tool call",
  summary: "Summary",
};
const TONE_SAYS: Record<string, string> = {
  live: "running",
  done: "finished",
  carried: "finished, some calls failed",
  attention: "failed",
  "": "no conversation",
};

// A row's icon: what its latest turn mostly did. The last agent it ran, else
// asking you, else answering directly.
function turnIcon(turn: Turn): Icon {
  const agent = turn.stages.filter((s) => s.kind === "agent").at(-1);
  if (agent) return agentIcon(agent.name);
  if (turn.status !== "running" && askedYou(turn.stages)) return "ask";
  return "reply";
}

// Turns (newest first) into groups by conversation, keeping that order: a
// group stands where its newest turn does. A running turn's group leads.
function group(turns: Turn[]): Group[] {
  const groups = new Map<string, Group>();
  for (const t of turns) {
    const key = t.conversation_id ?? `job:${t.job_id}`;
    const g = groups.get(key) ?? { key, conversationId: t.conversation_id, turns: [] };
    g.turns.push(t);
    groups.set(key, g);
  }
  const all = [...groups.values()];
  const live = (g: Group) => g.turns.some((t) => t.status === "running");
  return [...all.filter(live), ...all.filter((g) => !live(g))];
}

function pipTone(t: Turn, conversationId: string | null): string {
  if (t.status === "running") return "live";
  if (t.status === "error" || t.status === "cancelled") return "attention";
  if (turnFailures(t)) return "carried";
  return conversationId ? "done" : "";
}

function count(n: number, one: string): string {
  return `${n} ${one}${n === 1 ? "" : "S"}`;
}

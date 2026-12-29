"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import Link from "next/link";

import { useConversations } from "@/hooks/useConversations";
import { useMarkSeen } from "@/hooks/useTurns";
import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import type { Turn } from "@/lib/api";

import Card from "@/components/ui/Card";
import Pill from "@/components/ui/Pill";
import Skeleton from "@/components/ui/Skeleton";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/Tooltip";
import { formatWhen } from "@/lib/format/formatWhen";
import { liveLabel } from "@/lib/format/liveLabel";
import KindIcon, { agentIcon, type Icon } from "../jobs/KindIcon";
import { askedYou } from "../jobs/StageBar";
import { detailsHref } from "../jobs/TurnDetailsHost";
import { turnDid, turnFailures } from "../jobs/whatItDid";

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
  // Conversations with a turn that finished since you looked (Monitor §13.1).
  const fresh = groups.filter((g) => g.turns.some((t) => !t.seen)).length;
  const markSeen = useMarkSeen();
  return (
    <section className="section home-turns" aria-labelledby="turns">
      <Card className="home-turns-card">
        <div className="card-head">
          <div className="card-head-text">
            <h2 className="card-title" id="turns">
              Latest
            </h2>
            {(running > 0 || fresh > 0) && (
              <span className="card-sub">
                {[running && `${running} running`, fresh && `${fresh} new since you looked`].filter(Boolean).join(" · ")}
              </span>
            )}
          </div>
          {fresh > 0 && (
            <button type="button" className="home-turns-seen" onClick={() => markSeen({ all: true })}>
              Mark all seen
            </button>
          )}
        </div>
        {query.isPending ? (
          <TurnsSkeleton />
        ) : query.isError ? (
          <p className="server-empty home-turns-empty">Couldn&apos;t load turns: {query.error.message}</p>
        ) : shown.length ? (
          <ol className="home-turn-list">
            {shown.map((g) => (
              <li key={g.key}>
                <Row group={g} feed={feed} />
              </li>
            ))}
          </ol>
        ) : (
          <p className="server-empty home-turns-empty">No turns yet.</p>
        )}
      </Card>
    </section>
  );
}

// Placeholder rows the shape of real ones, so the card holds its height while turns load.
const SKELETON_TITLES = ["46%", "34%", "58%", "40%"];

function TurnsSkeleton() {
  return (
    <div aria-busy="true">
      <span className="visually-hidden">Loading turns…</span>
      <ol className="home-turn-list" aria-hidden="true">
        {SKELETON_TITLES.map((w) => (
          <li key={w}>
            <div className="home-turn skeleton-row">
              <span className="home-turn-open">
                <Skeleton shape="block" width={24} height={24} />
                <Skeleton width={w} height={12} />
                <Skeleton width={40} height={10} />
              </span>
              <Skeleton shape="block" className="home-turn-details-skeleton" width={32} height={32} />
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Row({ group, feed }: { group: Group; feed: MonitorFeed }) {
  const latest = group.turns[0];
  const title = useConversations().data?.find((c) => c.id === group.conversationId)?.title ?? latest.conversation_title;
  const running = group.turns.find((t) => t.status === "running");
  const live = running ? feed.running.find((j) => j.job_id === running.job_id) : undefined;
  const failed = group.turns.reduce((n, t) => n + turnFailures(t), 0);

  const name = title ?? (running ? "New conversation" : group.conversationId ? latest.question ?? "Untitled" : "Deleted conversation");
  const tag: { text: string; tone: "virgil" | "attention" | "neutral"; hint: string } | null = running
    ? { text: "Running", tone: "virgil", hint: "A turn is running now" }
    : latest.status === "error"
      ? { text: "Failed", tone: "attention", hint: "The latest turn failed" }
      : latest.status === "cancelled"
        ? { text: "Stopped", tone: "neutral", hint: "The latest turn was stopped" }
        : failed
          ? // It finished anyway: noted, not alarming (Monitor §13.1).
            { text: `${failed} ✕`, tone: "attention", hint: `${failed === 1 ? "1 call" : `${failed} calls`} failed; it carried on and finished` }
          : askedYou(latest.stages)
            ? { text: "Asked you", tone: "virgil", hint: "Virgil asked you a question" }
            : null;
  const did = running ? (live ? liveLabel(live.steps, live.status) : "Starting…") : turnDid(latest);
  const lead = group.turns.length > 1 ? `${group.turns.length} turns · latest: ` : "";
  const tone = running ? "live" : latest.status === "error" ? "attention" : failed ? "carried" : group.conversationId ? "done" : "";
  const icon = turnIcon(latest);
  // Turns that finished since you looked; opening the row sees them.
  const fresh = group.turns.filter((t) => !t.seen).length;

  const href = group.conversationId ? `/c/${group.conversationId}` : `/jobs/${latest.job_id}`;
  const details = detailsHref("/", group.conversationId ? { conversationId: group.conversationId } : { jobId: latest.job_id });
  return (
    <div className="home-turn">
      <Link className="home-turn-open" href={href} aria-label={`${group.conversationId ? "Open the conversation" : "Open the turn"}: ${name}`}>
        <span className={`home-turn-icon has-hint ${tone}`}>
          <KindIcon icon={icon} size={13} />
          <span className="home-turn-hint" aria-hidden="true">
            {ICON_SAYS[icon]} · {TONE_SAYS[tone]}
          </span>
        </span>
        <span className="home-turn-title">
          <span className={`home-turn-name${title ? "" : " untitled"}${running ? " live" : ""}${fresh ? " fresh" : ""}`}>{name}</span>
          {tag && (
            <Pill size="sm" tone={tag.tone} className="has-hint">
              {tag.text}
              <span className="home-turn-hint" aria-hidden="true">
                {tag.hint}
              </span>
            </Pill>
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
      <TooltipProvider delay={150}>
        <Tooltip>
          <TooltipTrigger
            render={
              <Link className="btn home-turn-details" href={details} scroll={false} aria-label={`Details for ${name}`} />
            }
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <rect x="3" y="4" width="18" height="16" rx="3" />
              <path d="M14 4v16M17 9h1M17 12h1" />
            </svg>
          </TooltipTrigger>
          <TooltipContent side="top" align="end" sideOffset={8} className="home-turn-tip-popup">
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
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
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

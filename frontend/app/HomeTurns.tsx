"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import Link from "next/link";

import { useConversations } from "@/hooks/useConversations";
import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import type { Turn } from "@/lib/api";

import { formatWhen } from "./formatWhen";
import { askedYou } from "./jobs/StageBar";
import { detailsHref } from "./jobs/TurnDetailsHost";
import { whatItDid } from "./jobs/whatItDid";
import { liveLabel } from "./liveLabel";
import Rise from "./Rise";

// Finished turns shown under the running ones; the Server sheet's Turns tab has more.
const SHOWN = 6;

// Home's turns (docs/specs/Monitor.md §13.1): what happened, in words. Running
// first, then the newest finished. No timings here: Details has them. The row
// opens the conversation; the Details key at its end opens what Virgil did.
export default function HomeTurns({ query, feed }: { query: UseQueryResult<Turn[]>; feed: MonitorFeed }) {
  const all = query.data ?? [];
  const running = all.filter((t) => t.status === "running");
  const finished = all.filter((t) => t.status !== "running").slice(0, SHOWN);
  const turns = [...running, ...finished];
  return (
    <section className="section home-turns" aria-labelledby="turns">
      <div className="section-head">
        <h2 className="section-title" id="turns">
          Turns
        </h2>
        <span className="status-line">{running.length ? `${running.length} RUNNING` : "LATEST FIRST"}</span>
      </div>
      <Rise className="card home-turns-card">
        {query.isPending ? (
          <p className="server-empty">Loading turns…</p>
        ) : query.isError ? (
          <p className="server-empty">Couldn&apos;t load turns: {query.error.message}</p>
        ) : turns.length ? (
          <ol className="home-turn-list">
            {turns.map((turn) => (
              <li key={turn.job_id}>
                <Row turn={turn} feed={feed} />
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

function Row({ turn, feed }: { turn: Turn; feed: MonitorFeed }) {
  const title = useConversations().data?.find((c) => c.id === turn.conversation_id)?.title ?? turn.conversation_title;
  const running = turn.status === "running";
  const live = running ? feed.running.find((j) => j.job_id === turn.job_id) : undefined;
  const failed = turn.stages.reduce((n, s) => n + s.fail_ms.length, 0);
  const asked = !running && askedYou(turn.stages);

  const name = title ?? (running ? "New conversation" : turn.conversation_id ? turn.question ?? "Untitled" : "Deleted conversation");
  const untitled = !title;
  const tag = running
    ? { text: "Running", tone: "virgil" }
    : turn.status === "error"
      ? { text: "Failed", tone: "attention" }
      : turn.status === "cancelled"
        ? { text: "Stopped", tone: "" }
        : failed
          ? // It finished anyway: noted, not alarming (Monitor §13.1).
            { text: `${failed} failed`, tone: "" }
          : asked
            ? { text: "Asked you", tone: "virgil" }
            : null;
  const did = running
    ? live
      ? liveLabel(live.steps, live.status)
      : "Starting…"
    : whatItDid({ tools: toolsRun(turn, failed), agents: turn.agents.filter((a) => a !== "ask_user").length, asked, status: turn.status });

  const href = turn.conversation_id ? `/c/${turn.conversation_id}` : `/jobs/${turn.job_id}`;
  return (
    <div className="home-turn">
      <Link className="home-turn-open" href={href} title={turn.conversation_id ? "Open the conversation" : "Open the turn"}>
        <span className="home-turn-status">
          {running ? <span className="trace-pulse small" aria-hidden="true" /> : <span className={`dot ${tag?.tone === "attention" ? "attention" : "done"}`} aria-hidden="true" />}
        </span>
        <span className="home-turn-main">
          <span className="home-turn-title">
            <span className={`home-turn-name${untitled ? " untitled" : ""}${running ? " live" : ""}`}>{name}</span>
            {tag && <span className={`pill small ${tag.tone}`}>{tag.text}</span>}
          </span>
          <span className="home-turn-did">{did}</span>
        </span>
        <time className="home-turn-when meta" dateTime={turn.created_at}>
          {formatWhen(turn.created_at)}
        </time>
      </Link>
      <Link className="btn home-turn-details" href={detailsHref("/", turn.job_id)} scroll={false} aria-label={`Details for ${name}`}>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="3" y="4" width="18" height="16" rx="3" />
          <path d="M14 4v16M17 9h1M17 12h1" />
        </svg>
        <span className="home-turn-details-text">Details</span>
      </Link>
    </div>
  );
}

// The turn's tool calls that ran. The list marks a call skipped for the
// per-step limit as not ok, like a failure; skipped ones take 0 ms, so a 0 ms
// "failure" is dropped, and the stages' count of real failures caps the rest.
function toolsRun(turn: Turn, failed: number): { name: string; ok: boolean }[] {
  let failures = 0;
  return turn.tools.flatMap<{ name: string; ok: boolean }>((t) => {
    if (t.ok) return [{ name: t.name ?? "a tool", ok: true }];
    if (t.latency_ms === 0 || failures >= failed) return [];
    failures += 1;
    return [{ name: t.name ?? "a tool", ok: false }];
  });
}

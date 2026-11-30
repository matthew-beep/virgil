"use client";

import Link from "next/link";
import { useEffect, useMemo } from "react";

import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import { useTimeline } from "@/hooks/useTurns";
import { ApiError, type TimelineEntry } from "@/lib/api";

import { levelTone, seconds, summarize, when } from "./serverFormat";

// Wait this long after the feed's last message for a running turn before
// refetching its timeline, so a burst of lines is one request.
const SETTLE_MS = 400;

// One turn start to finish (docs/specs/Monitor.md §9, §13 "Picking a job"): its
// events, steps and server lines in time order, from GET /api/jobs/{id}/timeline.
// While it runs, each message the feed carries for it refetches the timeline.
export default function TurnView({
  jobId,
  feed,
  onClose,
}: {
  jobId: string;
  feed: MonitorFeed;
  onClose: () => void;
}) {
  const query = useTimeline(jobId);
  const timeline = query.data;
  const running = feed.running.some((j) => j.job_id === jobId);

  // What the feed has seen of this turn: it changes whenever something lands.
  const hex = jobId.replace(/-/g, "");
  const rid = timeline?.request_id;
  const live = feed.running.find((j) => j.job_id === jobId);
  const signature = [
    running,
    live?.steps.length ?? 0,
    feed.lines.filter((l) => l.type === "log" && (l.job_id === hex || (rid && l.request_id === rid))).length,
    feed.events.filter((e) => e.job_id === jobId).length,
  ].join();

  const { refetch } = query;
  const settled = timeline?.status !== "running";
  useEffect(() => {
    // A finished turn changes no more, except to see that it finished.
    if (settled && !running) return;
    const t = setTimeout(() => void refetch(), SETTLE_MS);
    return () => clearTimeout(t);
  }, [signature, settled, running, refetch]);

  const entries = timeline?.entries ?? [];
  const zero = useMemo(() => (entries.length ? Date.parse(entries[0].at) : 0), [entries]);

  return (
    <aside className="turn-view" aria-label="Turn">
      <header className="turn-view-head">
        <div className="turn-view-title">
          <span className="meta">
            {timeline ? `${when(timeline.created_at)} · ${timeline.type}` : "Turn"} · job {jobId.slice(0, 8)}
          </span>
          <Link className="turn-view-link" href={`/jobs/${jobId}`}>
            Open job page
          </Link>
          {timeline?.conversation_id ? (
            <Link className="turn-view-link" href={`/c/${timeline.conversation_id}`}>
              Open conversation
            </Link>
          ) : null}
        </div>
        {timeline && (
          <span className={`pill small ${timeline.status === "done" ? "done" : timeline.status === "running" ? "" : "attention"}`}>
            {timeline.status}
            {timeline.finished_at && ` · ${seconds(Date.parse(timeline.finished_at) - Date.parse(timeline.created_at))}`}
          </span>
        )}
        <button type="button" className="btn sheet-close" aria-label="Close the turn" onClick={onClose}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </header>
      {timeline?.error && <p className="turn-view-error">{timeline.error}</p>}

      <div className="output-scroll">
        {query.isPending ? (
          <p className="server-empty pad">Loading the turn…</p>
        ) : query.isError ? (
          <p className="server-empty pad">
            {query.error instanceof ApiError && query.error.status === 404 ? "No such turn." : `Couldn't load it: ${query.error.message}`}
          </p>
        ) : (
          <ol className="tl">
            {entries.map((entry, i) => (
              <Entry key={i} entry={entry} offset={Date.parse(entry.at) - zero} />
            ))}
            {running && (
              <li className="tl-row tl-live">
                <span className="tl-at" />
                <span className="trace-pulse small" aria-hidden="true" />
                <span className="tl-text">running…</span>
              </li>
            )}
          </ol>
        )}
      </div>
      <footer className="sheet-foot meta">
        {entries.length} entries · times from the first · a step lands when it finishes
      </footer>
    </aside>
  );
}

// One timeline row; the job page's Raw timeline and Logs tabs use it too.
export function Entry({ entry, offset }: { entry: TimelineEntry; offset: number }) {
  const tone = levelTone(entry.level);
  return (
    <li className={`tl-row ${entry.source} ${tone}`}>
      <details>
        <summary>
          <span className="tl-at">+{(offset / 1000).toFixed(2)}s</span>
          <span className={`tl-source ${entry.source}`}>{entry.source}</span>
          <span className="tl-kind">{entry.kind}</span>
          <span className="tl-text">{describe(entry)}</span>
          {entry.latency_ms !== null && <span className="tl-ms">{seconds(entry.latency_ms)}</span>}
        </summary>
        <pre className="ev-data">{JSON.stringify(entry.data, null, 2)}</pre>
      </details>
    </li>
  );
}

// One entry as a phrase: what was decided, called, or logged.
function describe({ source, kind, data }: TimelineEntry): string {
  const d = data as Record<string, any>;
  if (source === "line") return String(d.message ?? "").split("\n")[0];
  if (source === "event") return summarize(d);
  if (kind === "tool") {
    const args = Object.values(d.args ?? {}).filter((v) => typeof v === "string").join(", ");
    return `${d.agent ?? ""} · ${d.name}(${clip(args, 80)})${d.ok === false ? ` failed: ${d.error ?? ""}` : ""}`;
  }
  if (kind === "agent_decision") {
    if (Array.isArray(d.calls) && d.calls.length) return `${d.agent} calls ${d.calls.map((c: { name: string }) => c.name).join(", ")}`;
    return `${d.agent} reports back${d.outcome ? ` (${d.outcome})` : ""}${d.findings ? `: ${clip(d.findings, 100)}` : ""}`;
  }
  // The orchestrator's decision.
  if (d.next_action && d.next_action !== "ask_user") return `→ ${d.next_action}${d.query ? `: “${clip(d.query, 100)}”` : ""}`;
  return d.next_action === "ask_user" ? "→ ask the user" : "→ answer";
}

function clip(s: string, n: number): string {
  return s.length > n ? `${s.slice(0, n - 1)}…` : s;
}

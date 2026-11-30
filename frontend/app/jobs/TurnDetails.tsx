"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { useApi } from "@/hooks/ApiProvider";
import { useConversations } from "@/hooks/useConversations";
import { useTimeline } from "@/hooks/useTurns";
import { ApiError, cancelJob, type Stage, type Timeline, type TurnStage } from "@/lib/api";

import { formatWhen } from "../formatWhen";
import { seconds } from "../serverFormat";
import { Entry } from "../TurnView";
import { itemFields, itemSummary } from "./jobStory";
import { StageCard, type Pick } from "./JobView";
import StageBar from "./StageBar";
import { whatItDid } from "./whatItDid";
import "./TurnDetails.css";

// While the turn runs, refetch its timeline this often (as the job page does).
const POLL_MS = 1_000;

// Details: what Virgil did in one turn, in a panel over Home (docs/specs/Monitor.md
// §13.1). Read top to bottom: the outcome, what it did in words, the actions, the
// stage bar, the stages, their calls, then the turn's own server lines. Everything
// comes from the turn's timeline; nothing is worked out here that it doesn't say.
export default function TurnDetails({ jobId, onClose }: { jobId: string; onClose: () => void }) {
  const query = useTimeline(jobId);
  const timeline = query.data;
  const running = timeline?.status === "running";
  const { refetch } = query;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => void refetch(), POLL_MS);
    return () => clearInterval(t);
  }, [running, refetch]);

  // The panel goes into <body>, which only exists in the browser: render once
  // mounted (a page opened at ?turn= is also rendered on the server).
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  // Escape closes it; focus moves into it on open, for keyboards and screen readers.
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!mounted) return;
    panel.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, mounted]);

  if (!mounted) return null;

  // Into <body>: Home's container moves (stepping away), which would carry a
  // fixed panel with it.
  return createPortal(
    <div className="details-layer">
      <button type="button" className="details-backdrop" aria-label="Close details" onClick={onClose} tabIndex={-1} />
      <aside ref={panel} className="details" role="dialog" aria-modal="true" aria-label="Turn details" tabIndex={-1}>
        <button type="button" className="btn details-close" aria-label="Close details" onClick={onClose}>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
        {query.isPending ? (
          <p className="details-empty">Loading the turn…</p>
        ) : query.isError ? (
          <p className="details-empty">
            {query.error instanceof ApiError && query.error.status === 404 ? "No such turn." : `Couldn't load it: ${query.error.message}`}
          </p>
        ) : (
          <Body timeline={timeline!} />
        )}
      </aside>
    </div>,
    document.body,
  );
}

function Body({ timeline }: { timeline: Timeline }) {
  const api = useApi();
  const conversation = useConversations().data?.find((c) => c.id === timeline.conversation_id);
  const running = timeline.status === "running";

  // The running clock, between refetches.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [running]);
  const total = (timeline.finished_at ? Date.parse(timeline.finished_at) : now) - Date.parse(timeline.created_at);

  const [stopping, setStopping] = useState(false);
  const [pick, setPick] = useState<Pick | null>(null);
  const [linesOpen, setLinesOpen] = useState(false);

  const calls = timeline.stages.flatMap((s) => s.items.filter((i) => i.kind !== "event"));
  const failed = calls.filter((i) => i.status === "error").length;
  const tools = timeline.stages.flatMap((s) => s.items.filter((i) => i.kind === "tool" && i.status !== "skipped"));
  const lastDecision = timeline.stages.filter((s) => s.kind === "decision").at(-1);
  const did = running
    ? (timeline.stages.at(-1) ? `Working: ${stageNow(timeline.stages.at(-1)!)}` : "Deciding what to do…")
    : whatItDid({
        tools: tools.map((t) => ({ name: t.name, ok: t.status === "ok" })),
        agents: timeline.stages.filter((s) => s.kind === "agent").length,
        asked: lastDecision?.next_action === "ask_user",
        status: timeline.status,
      });
  const lines = timeline.entries.filter((e) => e.source === "line");
  const zero = timeline.entries.length ? Date.parse(timeline.entries[0].at) : Date.parse(timeline.created_at);

  return (
    <div className="details-body">
      {/* 1. Status and outcome */}
      <span className={`status-line details-status ${outcomeTone(timeline, failed)}`}>{outcome(timeline, failed, total)}</span>

      {/* 2. Title, and what it did */}
      <div className="details-head">
        <h2 className="details-title">{conversation?.title ?? (timeline.conversation_id ? "New conversation" : "Deleted conversation")}</h2>
        <p className="details-did">{did}</p>
        {timeline.error && <p className="details-error">{timeline.error}</p>}
      </div>

      {/* 3. Actions */}
      <div className="details-actions">
        {timeline.conversation_id && (
          <Link className="btn primary" href={`/c/${timeline.conversation_id}`}>
            Open the conversation
          </Link>
        )}
        <Link className="btn" href={`/jobs/${timeline.job_id}`}>
          Full page
        </Link>
        {running && (
          <button
            type="button"
            className="btn"
            disabled={stopping}
            onClick={() => {
              setStopping(true);
              cancelJob(api, timeline.job_id).catch(() => setStopping(false));
            }}
          >
            {stopping ? "Stopping…" : "Stop"}
          </button>
        )}
      </div>

      {/* 4. The stage bar and the total */}
      {timeline.stages.length > 0 && (
        <div className="details-bar">
          <StageBar stages={timeline.stages.map(slim)} total={Math.max(total, 1)} />
          <span className="meta">
            {seconds(Math.max(0, total))}
            {running && "…"} · {count(calls.filter((c) => c.kind === "llm").length, "model call")} ·{" "}
            {count(tools.length, "tool call")}
          </span>
        </div>
      )}

      {/* 5–6. The stages, opening into their calls */}
      <div className="details-stages">
        {timeline.stages.map((stage) => (
          <StageCard
            key={stage.n}
            stage={stage}
            pick={pick}
            onPick={(p) => setPick(pick && pick.stage === p.stage && pick.index === p.index ? null : p)}
            startOpen={stage.failed > 0 || stage.status === "running"}
            detail={(item, s) => (
              <div className="details-call">
                <p>{itemSummary(item, s)}</p>
                <dl>
                  {itemFields(item, s)
                    .filter((f) => f.k !== "stage")
                    .map((f) => (
                      <div key={f.k}>
                        <dt>{f.k}</dt>
                        <dd>{f.v}</dd>
                      </div>
                    ))}
                </dl>
              </div>
            )}
          />
        ))}
        {!timeline.stages.length && <p className="details-empty">{running ? "Deciding what to do…" : "Nothing recorded for this turn."}</p>}
      </div>

      {/* 7–8. The turn's own server lines, then the whole log */}
      <div className="details-lines">
        <button type="button" className="job-link" aria-expanded={linesOpen} onClick={() => setLinesOpen(!linesOpen)}>
          {linesOpen ? "Hide server logs" : `Server logs for this turn · ${count(lines.length, "line")}`}
        </button>
        {linesOpen && (
          <div className="details-lines-box">
            {lines.length ? (
              <ol className="tl">
                {lines.map((entry, i) => (
                  <Entry key={i} entry={entry} offset={Date.parse(entry.at) - zero} />
                ))}
              </ol>
            ) : (
              <p className="details-empty">No server lines for this turn. They&apos;re kept 7 days.</p>
            )}
          </div>
        )}
        <Link className="job-link" href={`/logs?turn=${timeline.job_id}`}>
          See them among everything else
        </Link>
      </div>
    </div>
  );
}

// "FINISHED · 17:23 · 2 CALLS FAILED, CARRIED ON"
function outcome(t: Timeline, failed: number, total: number): string {
  const at = formatWhen(t.finished_at ?? t.created_at);
  switch (t.status) {
    case "running":
      return `Running · ${seconds(Math.max(0, total))}`;
    case "cancelled":
      return `Stopped · ${at}`;
    case "error":
      return `Failed · ${at}`;
    default:
      return `Finished · ${at} · ${failed ? `${count(failed, "call")} failed, carried on` : "all ok"}`;
  }
}

function outcomeTone(t: Timeline, failed: number): string {
  if (t.status === "running") return "live";
  if (t.status === "error" || t.status === "cancelled") return "attention";
  return failed ? "carried" : "";
}

// The running stage, in a few words.
function stageNow(stage: Stage): string {
  if (stage.kind === "decision") return "deciding what to do";
  if (stage.kind === "reply") return "writing the reply";
  if (stage.kind === "summary") return "summarizing the conversation";
  const last = stage.items.filter((i) => i.kind === "tool").at(-1);
  return last ? `${stage.name}, after ${last.name}` : `${stage.name}, starting`;
}

// A full stage as the bar's slim one.
function slim(s: Stage): TurnStage {
  return {
    kind: s.kind,
    name: s.name,
    start_ms: s.start_ms,
    ms: s.ms,
    status: s.status,
    next_action: s.next_action,
    tool_calls: s.tool_calls,
    fail_ms: s.items.filter((i) => i.kind !== "event" && i.status === "error").map((i) => i.end_ms),
  };
}

function count(n: number, one: string): string {
  return `${n} ${one}${n === 1 ? "" : "s"}`;
}

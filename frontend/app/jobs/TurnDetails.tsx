"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { useApi } from "@/hooks/ApiProvider";
import { useConversations } from "@/hooks/useConversations";
import { useConversationTurns, useTimeline } from "@/hooks/useTurns";
import { ApiError, cancelJob, type Stage, type StageItem, type Timeline, type Turn } from "@/lib/api";

import { formatWhen } from "../formatWhen";
import { copyText } from "../MessageToolbar";
import KindIcon, { agentIcon, type Icon } from "./KindIcon";
import { agentLabel, isSlow, itemDetail, itemFields, itemSummary, stageLine, stageTitle } from "./jobStory";
import { turnDid, turnFailures, whatItDid } from "./whatItDid";
import "./TurnDetails.css";

// While a turn runs, refetch it this often (as the job page does).
const POLL_MS = 1_000;

// Details (canvas board G11, docs/specs/Monitor.md §13.1): a conversation's
// turns in a panel over Home, newest first. Each folds open into its timeline:
// when each step started, what it was, a bar on the turn's one scale, and how
// long it took, calls nested under their agent. Everything comes from the
// turns list and each turn's timeline; nothing is worked out here that they
// don't say.
//
// Opened for a conversation, or for one turn: that turn is shown in its
// conversation, unfolded, or alone when it has none.
export default function TurnDetails({
  conversationId,
  jobId,
  onClose,
}: {
  conversationId: string | null;
  jobId: string | null;
  onClose: () => void;
}) {
  // A lone turn: its timeline says which conversation it's in.
  const lone = useTimeline(conversationId ? null : jobId);
  const convId = conversationId ?? lone.data?.conversation_id ?? null;

  // The panel goes into <body>, which only exists in the browser: render once
  // mounted (a page opened at ?conv= is also rendered on the server).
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
      <aside ref={panel} className="details" role="dialog" aria-modal="true" aria-label="Details" tabIndex={-1}>
        {lone.isPending && !conversationId ? (
          <Empty onClose={onClose}>Loading the turn…</Empty>
        ) : lone.isError ? (
          <Empty onClose={onClose}>
            {lone.error instanceof ApiError && lone.error.status === 404 ? "No such turn." : `Couldn't load it: ${lone.error.message}`}
          </Empty>
        ) : convId ? (
          <Conversation conversationId={convId} openJob={jobId} onClose={onClose} />
        ) : (
          <LoneTurn timeline={lone.data!} onClose={onClose} />
        )}
      </aside>
    </div>,
    document.body,
  );
}

function Empty({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  return (
    <div className="details-body">
      <div className="details-head">
        <span className="details-empty">{children}</span>
        <CloseKey onClose={onClose} />
      </div>
    </div>
  );
}

// A conversation: its header, then its turns. The newest is open, and so is
// the one the URL named, and any running.
function Conversation({ conversationId, openJob, onClose }: { conversationId: string; openJob: string | null; onClose: () => void }) {
  const query = useConversationTurns(conversationId);
  const title = useConversations().data?.find((c) => c.id === conversationId)?.title;
  const turns = query.data ?? [];
  const [showModel, setShowModel] = useState(false);

  // A turn running here: refetch the list so its row ends when it does.
  const running = turns.some((t) => t.status === "running");
  const { refetch } = query;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => void refetch(), POLL_MS * 2);
    return () => clearInterval(t);
  }, [running, refetch]);

  const failed = turns.reduce((n, t) => n + turnFailures(t), 0);
  const latest = turns[0];
  const kicker = latest
    ? [
        turns.length > 1 ? `${turns.length} turns` : null,
        `latest ${formatWhen(latest.created_at)}`,
        running ? "running" : failed ? `${failed} failed, carried on` : "all ok",
      ]
        .filter(Boolean)
        .join(" · ")
    : "";

  return (
    <div className="details-body">
      <Head kicker={kicker} tone={running ? "live" : failed ? "carried" : ""} title={title ?? (query.isPending ? "" : latest?.conversation_title ?? "Conversation")} onClose={onClose} />
      <div className="details-actions">
        <Link className="btn primary" href={`/c/${conversationId}`}>
          Open conversation
        </Link>
        <span className="details-actions-space" />
        <ModelToggle on={showModel} onChange={setShowModel} />
      </div>
      {query.isPending ? (
        <p className="details-empty">Loading its turns…</p>
      ) : query.isError ? (
        <p className="details-empty">Couldn&apos;t load its turns: {query.error.message}</p>
      ) : turns.length ? (
        <ol className="details-turns">
          {turns.map((t, i) => (
            <li key={t.job_id}>
              <TurnBlock
                jobId={t.job_id}
                summary={t}
                n={turns.length - i}
                startOpen={i === 0 || t.job_id === openJob || t.status === "running"}
                showModel={showModel}
              />
            </li>
          ))}
        </ol>
      ) : (
        <p className="details-empty">No turns in this conversation.</p>
      )}
    </div>
  );
}

// A turn with no conversation (deleted, or an errand), on its own.
function LoneTurn({ timeline, onClose }: { timeline: Timeline; onClose: () => void }) {
  const [showModel, setShowModel] = useState(false);
  return (
    <div className="details-body">
      <Head kicker={`${timeline.type} · ${formatWhen(timeline.created_at)}`} tone="" title="Deleted conversation" onClose={onClose} />
      <div className="details-actions">
        <span className="details-actions-space" />
        <ModelToggle on={showModel} onChange={setShowModel} />
      </div>
      <TurnBlock jobId={timeline.job_id} summary={null} n={1} startOpen showModel={showModel} />
    </div>
  );
}

function Head({ kicker, tone, title, onClose }: { kicker: string; tone: string; title: string; onClose: () => void }) {
  return (
    <div className="details-head">
      <div className="details-head-text">
        <span className={`status-line details-status ${tone}`}>{kicker}</span>
        <h2 className="details-title">{title}</h2>
      </div>
      <CloseKey onClose={onClose} />
    </div>
  );
}

function CloseKey({ onClose }: { onClose: () => void }) {
  return (
    <button type="button" className="btn details-close" aria-label="Close details" onClick={onClose}>
      <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true">
        <path d="M6 6l12 12M18 6L6 18" />
      </svg>
    </button>
  );
}

// Model steps (an agent's LLM calls) are hidden by default: the tools say what it did.
function ModelToggle({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <button type="button" className={`btn details-model-key${on ? " on" : ""}`} aria-pressed={on} onClick={() => onChange(!on)}>
      {on ? "Model steps shown" : "Show model steps"}
    </button>
  );
}

// One turn: a line to fold it open by, then its timeline. Its timeline is
// fetched only once it's open.
function TurnBlock({
  jobId,
  summary,
  n,
  startOpen,
  showModel,
}: {
  jobId: string;
  summary: Turn | null;
  n: number;
  startOpen: boolean;
  showModel: boolean;
}) {
  const [open, setOpen] = useState(startOpen);
  const query = useTimeline(open ? jobId : null);
  const timeline = query.data;
  const running = (timeline?.status ?? summary?.status) === "running";

  const { refetch } = query;
  useEffect(() => {
    if (!open || !running) return;
    const t = setInterval(() => void refetch(), POLL_MS);
    return () => clearInterval(t);
  }, [open, running, refetch]);

  // The running clock, between refetches.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [running]);

  // A lone turn has no summary: nothing to show until its timeline loads.
  // (LoneTurn fills the shared query first, so today that's at once.)
  const known = timeline ?? summary;
  if (!known) return null;
  const createdAt = known.created_at;
  const finishedAt = timeline?.finished_at ?? summary?.finished_at ?? null;
  const status = known.status;
  const total = Math.max(0, (finishedAt ? Date.parse(finishedAt) : now) - Date.parse(createdAt));
  const failed = timeline ? timelineFailures(timeline) : summary ? turnFailures(summary) : 0;
  const did = running ? (timeline ? runningLine(timeline) : "Running…") : summary ? turnDid(summary) : timeline ? timelineDid(timeline) : "";
  const tag =
    status === "running"
      ? { text: "Running", tone: "virgil" }
      : status === "error"
        ? { text: "Failed", tone: "attention" }
        : status === "cancelled"
          ? { text: "Stopped", tone: "" }
          : failed
            ? { text: `${failed} ✕ · carried on`, tone: "attention" }
            : null;
  const stats = timeline ? callStats(timeline) : "";

  return (
    <div className={`details-turn${open ? " open" : ""}`}>
      <button type="button" className="details-turn-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="details-turn-top">
          <span className="details-turn-label">
            Turn {n} · {formatWhen(createdAt)}
          </span>
          {tag && <span className={`pill small ${tag.tone}`}>{tag.text}</span>}
          <span className="details-turn-space" />
          <span className="details-turn-total">
            {running && <span className="trace-pulse small" aria-hidden="true" />}
            {ms(total)}
            {stats && ` · ${stats}`}
          </span>
          <svg className="details-caret" width="9" height="9" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
            <path d="M2.5 4.5L6 8l3.5-3.5" />
          </svg>
        </span>
        <span className="details-turn-did">{did}</span>
      </button>
      {open &&
        (query.isPending ? (
          <p className="details-empty">Loading the turn…</p>
        ) : query.isError ? (
          <p className="details-empty">
            {query.error instanceof ApiError && query.error.status === 404 ? "No such turn." : `Couldn't load it: ${query.error.message}`}
          </p>
        ) : (
          <>
            {timeline!.error && <p className="details-error">{timeline!.error}</p>}
            {timeline!.stages.length ? (
              <TurnTimeline timeline={timeline!} total={Math.max(total, 1)} showModel={showModel} />
            ) : (
              <p className="details-empty">{running ? "Deciding what to do…" : "Nothing recorded for this turn."}</p>
            )}
            <TurnActions timeline={timeline!} />
          </>
        ))}
    </div>
  );
}

// A row of the timeline: a stage, or a call nested under its agent.
type Row = {
  key: string;
  depth: 0 | 1;
  icon: Icon;
  start: number;
  ms: number | null;
  status: "ok" | "error" | "skipped" | "running" | "cancelled";
  label: string;
  sub: string;
  mono: boolean;
  slow: boolean;
  // An agent folds its calls; everything else opens to its detail.
  fold: boolean;
  stage: Stage;
  items: StageItem[];
};

function TurnTimeline({ timeline, total, showModel }: { timeline: Timeline; total: number; showModel: boolean }) {
  const [folded, setFolded] = useState<Set<string>>(() => new Set());
  const [picked, setPicked] = useState<string | null>(null);

  const rows: Row[] = [];
  for (const stage of timeline.stages) {
    const key = `s${stage.n}`;
    const isAgent = stage.kind === "agent";
    rows.push({
      key,
      depth: 0,
      icon: isAgent ? agentIcon(stage.name) : stage.kind,
      start: stage.start_ms,
      ms: stage.ms,
      status: stage.status,
      label: stageTitle(stage),
      sub: stageLine(stage) + (isAgent && folded.has(key) ? " · folded" : ""),
      mono: false,
      slow: false,
      fold: isAgent && stage.items.some((i) => i.kind !== "event"),
      stage,
      items: stage.items.filter((i) => i.kind !== "event"),
    });
    if (!isAgent || folded.has(key)) continue;
    stage.items.forEach((item, i) => {
      if (item.kind === "event") return;
      if (item.kind === "llm" && !showModel && item.status !== "error") return;
      rows.push({
        key: `${key}-${i}`,
        depth: 1,
        icon: item.kind,
        start: Math.max(0, item.end_ms - (item.ms ?? 0)),
        ms: item.ms,
        status: item.status,
        label: item.kind === "llm" ? "model step" : item.name,
        sub: itemDetail(item),
        mono: item.kind === "tool",
        slow: isSlow(item),
        fold: false,
        stage,
        items: [item],
      });
    });
  }

  const pct = (ms: number) => `${Math.min(100, (ms / total) * 100)}%`;
  return (
    <div className="details-tl">
      <div className="details-tl-row details-tl-cols" aria-hidden="true">
        <span>At</span>
        <span>What happened</span>
        <span className="details-tl-scale">
          <span>0</span>
          <span>{ms(total / 2)}</span>
          <span>{ms(total)}</span>
        </span>
        <span className="details-tl-took">
          Took
        </span>
      </div>
      {rows.map((r) => {
        const open = picked === r.key;
        const tone = r.status === "error" ? "attention" : r.status === "skipped" ? "skipped" : "";
        return (
          <Fragment key={r.key}>
            <button
              type="button"
              className={`details-tl-row details-tl-item depth-${r.depth} ${tone}${open ? " picked" : ""}`}
              aria-expanded={r.fold ? !folded.has(r.key) : open}
              onClick={() =>
                r.fold
                  ? setFolded((f) => {
                      const next = new Set(f);
                      if (next.has(r.key)) next.delete(r.key);
                      else next.add(r.key);
                      return next;
                    })
                  : setPicked(open ? null : r.key)
              }
            >
              <span className="details-tl-at">
                +{ms(r.start)}
              </span>
              <span className="details-tl-what">
                <span className={`details-icon ${r.icon}${tone ? ` ${tone}` : ""}`}>
                  <KindIcon icon={r.icon} />
                </span>
                <span className={`details-tl-label${r.mono ? " mono" : ""}`}>{r.label}</span>
                {r.sub && <span className="details-tl-sub">{r.sub}</span>}
              </span>
              <span className="details-tl-track" aria-hidden="true">
                <span
                  className={`details-tl-bar ${r.icon} ${r.status}${r.fold ? " parent" : ""}`}
                  style={r.ms ? { left: pct(r.start), width: pct(r.ms) } : { left: pct(r.start), width: "2px" }}
                />
              </span>
              <span className={`details-tl-took ${tone || (r.slow ? "slow" : "")}`}>
                {r.status === "running" ? (
                  <span className="trace-pulse small" aria-label="running" />
                ) : r.status === "error" ? (
                  "failed"
                ) : r.status === "skipped" ? (
                  "skipped"
                ) : r.ms !== null ? (
                  ms(r.ms)
                ) : (
                  ""
                )}
              </span>
            </button>
            {open && (
              <div className="details-call">
                {r.items.length ? (
                  r.items.map((item, i) => (
                    <div key={i} className="details-call-one">
                      <p>{itemSummary(item, r.stage)}</p>
                      <dl>
                        {itemFields(item, r.stage)
                          .filter((f) => f.k !== "stage")
                          .map((f) => (
                            <div key={f.k}>
                              <dt>{f.k}</dt>
                              <dd>{f.v}</dd>
                            </div>
                          ))}
                      </dl>
                    </div>
                  ))
                ) : (
                  <p>{stageLine(r.stage)}</p>
                )}
              </div>
            )}
          </Fragment>
        );
      })}
    </div>
  );
}

// The open turn's own keys: its full page, its logs, Stop while it runs.
function TurnActions({ timeline }: { timeline: Timeline }) {
  const api = useApi();
  const [stopping, setStopping] = useState(false);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(t);
  }, [copied]);
  return (
    <div className="details-turn-actions">
      <Link className="details-link" href={`/jobs/${timeline.job_id}`}>
        Full page
      </Link>
      <button type="button" className="details-link" onClick={() => copyText(turnLog(timeline)).then((ok) => ok && setCopied(true))}>
        {copied ? "Copied" : "Copy logs"}
      </button>
      <Link className="details-link" href={`/logs?turn=${timeline.job_id}`}>
        Server logs
      </Link>
      {timeline.status === "running" && (
        <button
          type="button"
          className="btn details-stop"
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
  );
}

// Every duration in the panel, one unit: "55,612 ms".
function ms(n: number): string {
  return `${Math.round(n).toLocaleString()} ms`;
}

// "18 model · 27 tools"
function callStats(t: Timeline): string {
  const items = t.stages.flatMap((s) => s.items);
  const model = items.filter((i) => i.kind === "llm").length;
  const tools = items.filter((i) => i.kind === "tool" && i.status !== "skipped").length;
  return `${model} model · ${tools} tool${tools === 1 ? "" : "s"}`;
}

function timelineFailures(t: Timeline): number {
  return t.stages.reduce((n, s) => n + s.items.filter((i) => i.kind !== "event" && i.status === "error").length, 0);
}

// whatItDid for a turn known only by its timeline (a lone turn).
function timelineDid(t: Timeline): string {
  const tools = t.stages.flatMap((s) => s.items.filter((i) => i.kind === "tool" && i.status !== "skipped"));
  return whatItDid({
    tools: tools.map((i) => ({ name: i.name, ok: i.status === "ok" })),
    agents: t.stages.filter((s) => s.kind === "agent").length,
    asked: t.stages.filter((s) => s.kind === "decision").at(-1)?.next_action === "ask_user",
    status: t.status,
  });
}

// The running stage, in a few words.
function runningLine(t: Timeline): string {
  const stage = t.stages.at(-1);
  if (!stage) return "Deciding what to do…";
  if (stage.kind === "decision") return "Working: deciding what to do";
  if (stage.kind === "reply") return "Working: writing the reply";
  if (stage.kind === "summary") return "Working: summarizing the conversation";
  const last = stage.items.filter((i) => i.kind === "tool").at(-1);
  return `Working: ${agentLabel(stage.name)}, ${last ? `after ${last.name}` : "starting"}`;
}

// The whole turn as plain text, for pasting into an issue or a chat: a header,
// then every timeline entry (decisions, tool calls, server lines) with its full
// data, tracebacks included.
function turnLog(t: Timeline): string {
  const zero = t.entries.length ? Date.parse(t.entries[0].at) : Date.parse(t.created_at);
  const head = [
    `Virgil turn ${t.job_id} · ${t.status} · ${t.created_at}${t.finished_at ? ` → ${t.finished_at}` : ""}`,
    ...(t.error ? [`error: ${t.error}`] : []),
    `stages: ${t.stages.map((s) => `${s.name}(${s.status}${s.failed ? `, ${s.failed} failed` : ""})`).join(" → ") || "none"}`,
    "",
  ];
  const rows = t.entries.map((e) => {
    const at = `+${((Date.parse(e.at) - zero) / 1000).toFixed(2)}s`;
    const ms = e.latency_ms !== null ? ` ${e.latency_ms}ms` : "";
    return `${at} ${e.source}/${e.kind} ${e.level ?? ""}${ms} ${JSON.stringify(e.data)}`;
  });
  return [...head, ...rows].join("\n");
}

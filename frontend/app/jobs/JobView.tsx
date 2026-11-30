"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { useApi } from "@/hooks/ApiProvider";
import { useConversations } from "@/hooks/useConversations";
import { useTimeline } from "@/hooks/useTurns";
import { ApiError, cancelJob, type Stage, type StageItem, type Timeline } from "@/lib/api";

import Rise from "../Rise";
import { seconds, when } from "../serverFormat";
import { Entry } from "../TurnView";
import {
  ending,
  isSlow,
  itemDetail,
  itemFields,
  itemName,
  itemSummary,
  stageLine,
  stageTitle,
  stats,
} from "./jobStory";
import "./JobView.css";

// While the turn runs, refetch its timeline this often. One small request; the
// server's merge stays the only one (Monitor.md §4).
const POLL_MS = 1_000;
// A stage with more calls than this starts folded, unless something in it failed.
const OPEN_UP_TO = 8;

type Tab = "story" | "raw" | "logs";
const TABS: { value: Tab; label: string }[] = [
  { value: "story", label: "Execution" },
  { value: "raw", label: "Raw timeline" },
  { value: "logs", label: "Logs" },
];

// A call, by where it sits: "stage n · index".
export type Pick = { stage: number; index: number };

export default function JobView({ jobId }: { jobId: string }) {
  const query = useTimeline(jobId);
  const timeline = query.data;
  const running = timeline?.status === "running";
  const { refetch } = query;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => void refetch(), POLL_MS);
    return () => clearInterval(t);
  }, [running, refetch]);

  // The clock for a running turn's elapsed time, between refetches.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, [running]);

  const [tab, setTab] = useState<Tab>("story");

  return (
    <div className="stage scrolls job-page">
      <Rise className="job-bar">
        <Link className="btn job-back" href="/">
          <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
            <path d="M7.5 2.5L4 6l3.5 3.5" />
          </svg>
          Home
        </Link>
        <span className="job-bar-space" />
        <div className="seg job-tabs" role="group" aria-label="Job view">
          <span className="seg-pill" style={{ transform: `translateX(${TABS.findIndex((t) => t.value === tab) * 100}%)` }} aria-hidden="true" />
          {TABS.map((t) => (
            <button key={t.value} type="button" className="seg-option" aria-pressed={tab === t.value} onClick={() => setTab(t.value)}>
              {t.label}
            </button>
          ))}
        </div>
      </Rise>

      {query.isPending ? (
        <p className="job-empty">Loading the turn…</p>
      ) : query.isError ? (
        <p className="job-empty">
          {query.error instanceof ApiError && query.error.status === 404 ? "No such turn." : `Couldn't load it: ${query.error.message}`}
        </p>
      ) : (
        <Loaded timeline={timeline!} now={now} tab={tab} onTab={setTab} onRefetch={() => void refetch()} />
      )}
    </div>
  );
}

function Loaded({
  timeline,
  now,
  tab,
  onTab,
  onRefetch,
}: {
  timeline: Timeline;
  now: number;
  tab: Tab;
  onTab: (tab: Tab) => void;
  onRefetch: () => void;
}) {
  const api = useApi();
  const title = useConversations().data?.find((c) => c.id === timeline.conversation_id)?.title;
  const running = timeline.status === "running";
  const total = Math.max(1, (timeline.finished_at ? Date.parse(timeline.finished_at) : now) - Date.parse(timeline.created_at));
  const [cancelling, setCancelling] = useState(false);
  const cancel = () => {
    setCancelling(true);
    cancelJob(api, timeline.job_id)
      .catch(() => {})
      .finally(() => {
        setCancelling(false);
        onRefetch();
      });
  };

  // The default pick: the first failure, else the slowest model call.
  const fallback = useMemo(() => defaultPick(timeline.stages), [timeline.stages]);
  const [picked, setPicked] = useState<Pick | null>(null);
  const pick = picked ?? fallback;

  const asked = ending(timeline)?.tone === "asked";
  const status = running ? (
    <span className="pill virgil job-status">
      <span className="trace-pulse small" aria-hidden="true" /> running
    </span>
  ) : asked ? (
    <span className="pill virgil job-status">asked you</span>
  ) : (
    <span className={`pill job-status ${timeline.status === "done" ? "done" : "attention"}`}>{timeline.status}</span>
  );

  const zero = timeline.entries.length ? Date.parse(timeline.entries[0].at) : Date.parse(timeline.created_at);

  return (
    <>
      <Rise className="screen-head job-head">
        <div className="screen-head-text">
          <span className="meta">
            job {timeline.job_id.slice(0, 8)}
            {timeline.request_id && ` · req ${timeline.request_id.slice(0, 8)}`} · {when(timeline.created_at)}
            {timeline.finished_at && ` → ${when(timeline.finished_at)}`}
          </span>
          <h1 className="screen-title job-title">{title ?? "A turn"}</h1>
        </div>
        <span className="screen-head-side">
          {status}
          {running && (
            <button type="button" className="btn" onClick={cancel} disabled={cancelling}>
              {cancelling ? "Stopping…" : "Stop"}
            </button>
          )}
          {timeline.conversation_id && (
            <Link className="btn" href={`/c/${timeline.conversation_id}`}>
              Open conversation
            </Link>
          )}
        </span>
      </Rise>

      <Rise className="card job-stats" role="list" aria-label="Summary">
        {stats(timeline, now).map((s) => (
          <div key={s.k} className="job-stat" role="listitem">
            <span className="job-stat-k">{s.k}</span>
            <span className="job-stat-v">{s.v}</span>
            <span className={`job-stat-sub ${s.tone ?? ""}`}>{s.sub}</span>
          </div>
        ))}
      </Rise>

      <Rise className="card job-time" aria-label="Where the time went">
        <div className="job-time-head">
          <span className="status-line">Where the time went</span>
          <span className="job-key">
            <span className="job-mark attention" aria-hidden="true" /> failed
          </span>
          <span className="job-key">
            <span className="job-mark slow" aria-hidden="true" /> slow model call
          </span>
        </div>
        {timeline.stages.length ? (
          timeline.stages.map((stage) => <TimeRow key={stage.n} stage={stage} total={total} />)
        ) : (
          <p className="job-empty small">{running ? "Deciding what to do…" : "Nothing recorded for this turn."}</p>
        )}
      </Rise>

      {tab === "story" && (
        <div className="job-story">
          <section className="job-stages" aria-label="Execution">
            {timeline.stages.map((stage) => (
              <StageCard key={stage.n} stage={stage} pick={pick} onPick={setPicked} />
            ))}
            <Ending timeline={timeline} />
          </section>
          {fallback && <Detail timeline={timeline} pick={pick} onRaw={() => onTab("raw")} />}
        </div>
      )}

      {tab === "raw" && (
        <Rise className="card job-raw" aria-label="Raw timeline">
          <p className="meta job-raw-head">Events, steps and server lines, in time order · a step lands when it finishes</p>
          <ol className="tl">
            {timeline.entries.map((entry, i) => (
              <Entry key={i} entry={entry} offset={Date.parse(entry.at) - zero} />
            ))}
          </ol>
        </Rise>
      )}

      {tab === "logs" && <Logs timeline={timeline} zero={zero} />}
    </>
  );
}

function defaultPick(stages: Stage[]): Pick | null {
  let slowest: (Pick & { ms: number }) | null = null;
  for (const stage of stages) {
    for (const [index, item] of stage.items.entries()) {
      if (item.kind !== "event" && item.status === "error") return { stage: stage.n, index };
      if (item.kind === "llm" && (item.ms ?? 0) > (slowest?.ms ?? -1)) slowest = { stage: stage.n, index, ms: item.ms ?? 0 };
    }
  }
  return slowest && { stage: slowest.stage, index: slowest.index };
}

function TimeRow({ stage, total }: { stage: Stage; total: number }) {
  const pct = (ms: number) => `${Math.min(100, (ms / total) * 100)}%`;
  const marks = stage.items.flatMap((item, i) =>
    item.kind !== "event" && item.status === "error" ? [{ i, at: item.end_ms, tone: "attention" }] : isSlow(item) ? [{ i, at: item.end_ms, tone: "slow" }] : [],
  );
  return (
    <div className="job-time-row">
      <span className="job-time-name">{stage.name}</span>
      <span className="job-time-track">
        <span className={`job-time-bar ${stage.kind} ${stage.status}`} style={{ left: pct(stage.start_ms), width: pct(Math.max(stage.ms, total / 400)) }} />
        {marks.map((m) => (
          <span key={m.i} className={`job-mark ${m.tone}`} style={{ left: pct(m.at) }} />
        ))}
      </span>
      <span className="job-time-ms">
        {seconds(stage.ms)}
        {stage.status === "running" && "…"}
      </span>
    </div>
  );
}

// One stage as a card, opening into its calls. The Details panel over Home uses
// it too: there `startOpen` keeps calls closed unless something failed, and
// `detail` shows the picked call under its row instead of beside the stages.
export function StageCard({
  stage,
  pick,
  onPick,
  startOpen,
  detail,
}: {
  stage: Stage;
  pick: Pick | null;
  onPick: (p: Pick) => void;
  startOpen?: boolean;
  detail?: (item: StageItem, stage: Stage) => ReactNode;
}) {
  const holdsPick = pick?.stage === stage.n;
  const [open, setOpen] = useState(
    () => startOpen ?? (stage.failed > 0 || stage.status !== "ok" || stage.items.length <= OPEN_UP_TO || holdsPick),
  );
  // Calls worth listing: a decision's or reply's single call adds nothing to its line.
  const listed = stage.kind === "agent" || stage.items.length > 2;
  return (
    <div className="job-stage-wrap">
      <Rise className={`card job-stage ${stage.status}`}>
        <button
          type="button"
          className="job-stage-head"
          aria-expanded={listed ? open : undefined}
          onClick={() => listed && setOpen(!open)}
          disabled={!listed}
        >
          <span className="job-stage-n">{String(stage.n).padStart(2, "0")}</span>
          <span className={`job-stage-swatch ${stage.kind}`} aria-hidden="true" />
          <span className="job-stage-text">
            <span className="job-stage-name">{stageTitle(stage)}</span>
            <span className="job-stage-line">{stageLine(stage)}</span>
          </span>
          <span className="job-stage-ms">
            {stage.status === "running" && <span className="trace-pulse small" aria-hidden="true" />}
            {seconds(stage.ms)}
            {listed && (
              <svg className={`job-caret${open ? " open" : ""}`} width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                <path d="M2.5 4.5L6 8l3.5-3.5" />
              </svg>
            )}
          </span>
        </button>
        {listed && open && (
          <ol className="job-items">
            {stage.items.map((item, index) => (
              <li key={index}>
                <ItemRow
                  item={item}
                  stage={stage}
                  picked={holdsPick && pick?.index === index}
                  onPick={() => onPick({ stage: stage.n, index })}
                />
                {detail && holdsPick && pick?.index === index && detail(item, stage)}
              </li>
            ))}
            {stage.status === "running" && (
              <li className="job-item live">
                <span className="trace-pulse small" aria-hidden="true" />
                <span className="job-item-detail">working…</span>
              </li>
            )}
          </ol>
        )}
      </Rise>
    </div>
  );
}

function ItemRow({ item, stage, picked, onPick }: { item: StageItem; stage: Stage; picked: boolean; onPick: () => void }) {
  const tone = item.status === "error" ? "attention" : item.status === "skipped" ? "skipped" : isSlow(item) ? "slow" : "";
  return (
    <button type="button" className={`job-item ${tone}${picked ? " picked" : ""}`} aria-pressed={picked} onClick={onPick}>
      <span className={`job-item-dot ${item.kind}`} aria-hidden="true" />
      <span className="job-item-name">{itemName(item, stage)}</span>
      <span className="job-item-detail">{itemDetail(item)}</span>
      <span className="job-item-ms">
        {item.status === "error" ? "failed" : item.status === "skipped" ? "skipped" : item.ms !== null ? seconds(item.ms) : ""}
      </span>
    </button>
  );
}

function Ending({ timeline }: { timeline: Timeline }) {
  const end = ending(timeline);
  if (!end) return null;
  return (
    <div className="job-stage-wrap">
      <Rise className={`job-ending ${end.tone}`}>
        <span className="job-ending-text">{end.text}</span>
        {end.tone === "asked" && timeline.conversation_id && (
          <Link className="btn primary" href={`/c/${timeline.conversation_id}`}>
            Reply
          </Link>
        )}
      </Rise>
    </div>
  );
}

function Detail({ timeline, pick, onRaw }: { timeline: Timeline; pick: Pick | null; onRaw: () => void }) {
  const [tech, setTech] = useState(false);
  const stage = timeline.stages.find((s) => s.n === pick?.stage);
  const item = stage?.items[pick?.index ?? -1];
  return (
    <Rise className="card job-detail" aria-label="Selected call" aria-live="polite">
      {!stage || !item ? (
        <p className="job-empty small">That call is gone from the timeline.</p>
      ) : (
        <>
          <span className="status-line">{item.kind === "llm" ? "Model call" : item.kind === "tool" ? "Tool call" : "Event"}</span>
          <div className="job-detail-title">
            <span className={`job-detail-name ${item.status === "error" ? "attention" : ""}`}>
              {itemName(item, stage)}
              {item.status === "error" && " failed"}
            </span>
            <span className="job-detail-summary">{itemSummary(item, stage)}</span>
          </div>
          <dl className="job-fields">
            {itemFields(item, stage).map((f) => (
              <div key={f.k} className="job-field">
                <dt>{f.k}</dt>
                <dd>{f.v}</dd>
              </div>
            ))}
          </dl>
          <button type="button" className="job-link" aria-expanded={tech} onClick={() => setTech(!tech)}>
            {tech ? "Hide technical details" : "Technical details"}
          </button>
          {tech && <pre className="ev-data job-json">{JSON.stringify(item.data, null, 2)}</pre>}
          <button type="button" className="job-link" onClick={onRaw}>
            Show the raw timeline
          </button>
        </>
      )}
    </Rise>
  );
}

function Logs({ timeline, zero }: { timeline: Timeline; zero: number }) {
  const lines = timeline.entries.filter((e) => e.source === "line");
  const [all, setAll] = useState(false);
  const loud = lines.filter((e) => e.level !== "info" && e.level !== "debug");
  const shown = all ? lines : loud;
  return (
    <Rise className="card job-raw" aria-label="Server logs">
      <div className="job-raw-head job-logs-head">
        <span className="meta">
          Server lines for this turn · {all ? "all levels" : "warnings and up"} · kept 7 days
        </span>
        <button type="button" className="job-link" onClick={() => setAll(!all)}>
          {all ? "Warnings and up only" : `Show all ${lines.length}`}
        </button>
      </div>
      {shown.length ? (
        <ol className="tl">
          {shown.map((entry, i) => (
            <Entry key={i} entry={entry} offset={Date.parse(entry.at) - zero} />
          ))}
        </ol>
      ) : (
        <p className="job-empty small">{lines.length ? "No warnings or errors." : "No server lines for this turn."}</p>
      )}
    </Rise>
  );
}

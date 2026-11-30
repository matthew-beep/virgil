"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { useApi } from "@/hooks/ApiProvider";
import { useConversations } from "@/hooks/useConversations";
import type { MonitorFeed, RunningJob } from "@/hooks/useMonitorFeed";
import { cancelJob, type Turn } from "@/lib/api";

import StageBar, { stagesTotal } from "./jobs/StageBar";
import { liveLabel } from "./liveLabel";
import Rise from "./Rise";
import { seconds } from "./serverFormat";

// What's running (canvas "Virgil — Events log refinement", board G2): while
// a turn runs, a card above Home's rows; otherwise a chip in the header.
// "Waiting on you" joins them in Job view step 5.

// Replies only: a title or summary job isn't something you'd watch.
function watched(feed: MonitorFeed) {
  return feed.running.find((j) => j.job_type === "chat_reply") ?? feed.running[0];
}

export default function HomeNow({ feed, turns }: { feed: MonitorFeed; turns: Turn[] }) {
  const job = watched(feed);
  if (!job) return null;
  return <Running job={job} turn={turns.find((t) => t.job_id === job.job_id)} others={feed.running.length - 1} />;
}

// The header's chip: "Nothing running" and New chat, or how many are running
// (the card below says which).
export function NowChip({ feed }: { feed: MonitorFeed }) {
  const job = watched(feed);
  return (
    <span className="now-chip">
      {job ? (
        <>
          <span className="trace-pulse small" aria-hidden="true" />
          <span className="now-chip-text">{feed.running.length} running</span>
        </>
      ) : (
        <>
          <span className="dot done" aria-hidden="true" />
          <span className="now-chip-text">{feed.connected ? "Nothing running" : "Connecting…"}</span>
        </>
      )}
      <Link className="btn primary now-chip-key" href="/c/new">
        New chat
      </Link>
    </span>
  );
}

function Running({ job, turn, others }: { job: RunningJob; turn?: Turn; others: number }) {
  const api = useApi();
  const title = useConversations().data?.find((c) => c.id === job.conversation_id)?.title;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, []);
  const [stopping, setStopping] = useState(false);
  const stop = () => {
    setStopping(true);
    cancelJob(api, job.job_id).catch(() => setStopping(false));
  };

  const elapsed = turn ? now - Date.parse(turn.created_at) : null;
  const stages = turn?.stages ?? [];
  return (
    <Rise className="card home-now running" aria-label="Running now">
      <div className="home-now-top">
        <span className="trace-pulse small" aria-hidden="true" />
        <span className="status-line">Running now{others > 0 && ` · +${others} more`}</span>
        <span className="home-now-clock">{elapsed !== null ? seconds(Math.max(0, elapsed)) : ""}</span>
      </div>
      <h2 className="home-now-title">{title ?? turn?.question ?? "A new conversation"}</h2>
      <p className="home-now-label">{liveLabel(job.steps, job.status)}</p>
      {stages.length > 0 && <StageBar stages={stages} total={stagesTotal(stages, elapsed)} />}
      <div className="home-now-actions">
        <span className="home-now-ran meta">{stages.map((s) => s.name).join(" → ")}</span>
        <button type="button" className="btn" onClick={stop} disabled={stopping}>
          {stopping ? "Stopping…" : "Stop"}
        </button>
        <Link className="btn primary" href={`/jobs/${job.job_id}`}>
          Watch it run
        </Link>
      </div>
    </Rise>
  );
}

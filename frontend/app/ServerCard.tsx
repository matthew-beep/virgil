"use client";

import Link from "next/link";
import { useState } from "react";

import { useConversations } from "@/hooks/useConversations";
import { useMonitorFeed, type FeedLine, type RunningJob } from "@/hooks/useMonitorFeed";

import { liveLabel } from "./liveLabel";
import Rise from "./Rise";
import ServerSheet from "./ServerSheet";

// How many of the newest lines Home shows; the Server sheet has the rest.
const TAIL = 8;

// Home's view of the backend, live (docs/specs/Monitor.md §13 "Home tail"):
// what's running right now, then the last few server lines. The feed is open
// while Home is mounted and the tab visible; the Server sheet reads the same one.
export default function ServerCard() {
  const feed = useMonitorFeed();
  const [sheetOpen, setSheetOpen] = useState(false);
  const tail = feed.lines.slice(-TAIL);

  return (
    <section className="section server-section" aria-labelledby="server">
      <div className="section-head">
        <h2 className="section-title" id="server">
          Server
        </h2>
        <span className="status-line">
          {feed.connected ? (
            <>
              <span className="live-dot" aria-hidden="true" />
              {feed.running.length > 0 && `${feed.running.length} RUNNING · `}
              LIVE
            </>
          ) : (
            "CONNECTING"
          )}
        </span>
      </div>
      <Rise className="card server-card">
        {feed.running.length > 0 && (
          <ul className="server-running">
            {feed.running.map((job) => (
              <Running key={job.job_id} job={job} />
            ))}
          </ul>
        )}
        {tail.length ? (
          <ol className="server-lines" aria-live="off">
            {tail.map((line) => (
              <Line key={line.seq} line={line} />
            ))}
          </ol>
        ) : (
          <p className="server-empty">{feed.connected ? "Nothing logged yet." : "Waiting for the server…"}</p>
        )}
        <div className="server-foot">
          <button type="button" className="btn" onClick={() => setSheetOpen(true)}>
            Expand logs
          </button>
        </div>
      </Rise>
      <ServerSheet feed={feed} open={sheetOpen} onOpenChange={setSheetOpen} />
    </section>
  );
}

function Running({ job }: { job: RunningJob }) {
  const title = useConversations().data?.find((c) => c.id === job.conversation_id)?.title;
  const name = title ?? (job.job_type === "chat_reply" ? "New conversation" : job.job_type);
  return (
    <li className="server-job">
      <span className="trace-pulse small" aria-hidden="true" />
      {job.conversation_id ? (
        <Link className="server-job-title" href={`/c/${job.conversation_id}`}>
          {name}
        </Link>
      ) : (
        <span className="server-job-title">{name}</span>
      )}
      <span className="server-job-now">{liveLabel(job.steps, job.status)}</span>
    </li>
  );
}

export function Line({ line }: { line: FeedLine }) {
  if (line.type === "gap") {
    return (
      <li className="server-line gap">
        {line.dropped} {line.dropped === 1 ? "message" : "messages"} missed: this page fell behind
      </li>
    );
  }
  return (
    <li className={`server-line ${levelTone(line.level)}`} title={line.exc ?? undefined}>
      <time className="server-at" dateTime={line.at}>
        {clock(line.at)}
      </time>
      <span className={`dot ${levelTone(line.level)}`} />
      <span className="server-message">{line.message}</span>
      <span className="server-logger">{line.logger}</span>
    </li>
  );
}

export function levelTone(level: string): string {
  switch (level.toUpperCase()) {
    case "ERROR":
    case "CRITICAL":
      return "attention";
    case "WARNING":
      return "warning";
    default:
      return "";
  }
}

// 18:04:09, in the browser's time zone.
export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

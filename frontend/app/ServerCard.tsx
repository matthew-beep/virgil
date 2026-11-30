"use client";

import Link from "next/link";
import { useState } from "react";

import { useConversations } from "@/hooks/useConversations";
import type { FeedLine, MonitorFeed, RunningJob } from "@/hooks/useMonitorFeed";

import { liveLabel } from "./liveLabel";
import Rise from "./Rise";
import { clock, levelTone } from "./serverFormat";
import ServerSheet, { type SheetTab } from "./ServerSheet";

// How many of the newest lines Home shows; the Server sheet has the rest.
const TAIL = 8;

// Home's view of the backend, live (docs/specs/Monitor.md §13 "Home tail"):
// what's running right now, then the last few server lines. The feed is open
// while Home is mounted and the tab visible (HomeView owns it); the Server sheet
// reads the same one.
export default function ServerCard({ feed }: { feed: MonitorFeed }) {
  const [sheetOpen, setSheetOpen] = useState(false);
  const [tab, setTab] = useState<SheetTab>("output");
  // The turn picked in the sheet, kept while it's closed.
  const [focus, setFocus] = useState<string | null>(null);
  const openTurn = (jobId: string) => {
    setTab("turns");
    setFocus(jobId);
    setSheetOpen(true);
  };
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
              <Running key={job.job_id} job={job} onOpen={() => openTurn(job.job_id)} />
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
      <ServerSheet
        feed={feed}
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        tab={tab}
        onTab={setTab}
        focus={focus}
        onFocus={setFocus}
      />
    </section>
  );
}

function Running({ job, onOpen }: { job: RunningJob; onOpen: () => void }) {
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
      <button type="button" className="server-job-now" title="Open this turn" onClick={onOpen}>
        {liveLabel(job.steps, job.status)}
      </button>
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



"use client";

import Link from "next/link";
import { useState } from "react";

import type { FeedLine, MonitorFeed } from "@/hooks/useMonitorFeed";

import { formatWhen } from "./formatWhen";
import Rise from "./Rise";
import { clock, levelTone } from "./serverFormat";
import ServerSheet, { type SheetTab } from "./ServerSheet";

// What the buffer holds, counted: lines in the last minute, warnings and
// errors, and since when. The header's logs icon reads the same.
export function bufferCounts(feed: MonitorFeed) {
  const lines = feed.lines.filter((l) => l.type === "log");
  const now = Date.now();
  return {
    perMinute: lines.filter((l) => now - Date.parse(l.at) < 60_000).length,
    warnings: lines.filter((l) => l.level === "WARNING").length,
    errors: lines.filter((l) => l.level === "ERROR" || l.level === "CRITICAL").length,
    since: lines[0]?.at ?? null,
    latest: [...lines].reverse().find((l) => l.level !== "INFO") ?? null,
  };
}

// Home's view of the backend, live (docs/specs/Monitor.md §13 "Home tail"):
// what's running right now, then the last few server lines. The feed is open
// while Home is mounted and the tab visible (HomeView owns it); the Server sheet
// reads the same one.
export default function ServerCard({ feed }: { feed: MonitorFeed }) {
  const [sheetOpen, setSheetOpen] = useState(false);
  const [tab, setTab] = useState<SheetTab>("output");
  // The turn picked in the sheet, kept while it's closed.
  const [focus, setFocus] = useState<string | null>(null);
  const counts = bufferCounts(feed);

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
      <Rise className="card server-card summary">
        <dl className="server-counts">
          <div>
            <dt>Lines / min</dt>
            <dd>{counts.perMinute}</dd>
          </div>
          <div>
            <dt>Warnings</dt>
            <dd className={counts.warnings ? "warning" : ""}>{counts.warnings}</dd>
          </div>
          <div>
            <dt>Errors</dt>
            <dd className={counts.errors ? "attention" : ""}>{counts.errors}</dd>
          </div>
        </dl>
        {counts.latest && (
          <ol className="server-lines" aria-label="The latest warning">
            <Line line={{ ...counts.latest, seq: -1 }} />
          </ol>
        )}
        <div className="server-foot">
          <span className="meta server-since">{counts.since ? `Counted since ${formatWhen(counts.since)}` : feed.connected ? "Nothing logged yet" : "Waiting for the server…"}</span>
          <button type="button" className="server-sheet-key" onClick={() => {
            setTab("events");
            setSheetOpen(true);
          }}>
            Events &amp; turns
          </button>
          <Link className="btn" href="/logs">
            All server logs
          </Link>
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



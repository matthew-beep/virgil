"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { ISSUES_LIMIT, useIssues } from "@/hooks/useIssues";
import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import type { EventOut, Turn } from "@/lib/api";

import { formatWhen } from "./formatWhen";
import { carriedOnLine, describeIssue, groupIssues, headline } from "./issues";
import Rise from "./Rise";

const DAYS = 7;
// Rows of each kind shown; the rest are counted under them.
const SHOWN = 3;

// A link to the event's turn, or plain when it has none.
function IssueLink({ event, className, children }: { event: EventOut; className: string; children: React.ReactNode }) {
  if (!event.job_id) return <div className={className}>{children}</div>;
  return (
    <Link className={className} href={`/jobs/${event.job_id}`}>
      {children}
    </Link>
  );
}

// Home's issues tile (board G8): what went wrong in the last week. What needs
// a look gets a row each; what Virgil carried on from is a quiet line each.
export default function HomeIssues({ feed, turns }: { feed: MonitorFeed; turns: Turn[] }) {
  // Fixed while Home is open, so the query key holds still.
  const [since] = useState(() => new Date(Date.now() - DAYS * 86_400_000).toISOString());
  const query = useIssues(since);

  // A new warning or error on the feed (or a reconnect): fetch again.
  const { refetch } = query;
  const loud = feed.events.filter((e) => e.level !== "info").length;
  useEffect(() => {
    void refetch();
  }, [loud, feed.epoch, refetch]);

  const issues = useMemo(() => groupIssues(query.data?.events ?? [], turns), [query.data, turns]);
  const { title, sub } = headline(issues);
  const hidden = [issues.look, issues.carriedOn]
    .flatMap((groups) => groups.slice(SHOWN))
    .reduce((n, g) => n + g.count, 0);

  return (
    <section className="section" aria-labelledby="issues">
      <div className="section-head">
        <h2 className="section-title" id="issues">
          Issues
        </h2>
        <span className="status-line">{DAYS} DAYS</span>
      </div>
      <Rise className="card issues-card">
        {query.isPending ? (
          <p className="server-empty">Looking…</p>
        ) : query.isError ? (
          <p className="server-empty">Couldn&apos;t load them: {query.error.message}</p>
        ) : (
          <>
            <p className="issues-headline">{title}</p>
            {issues.look.length > 0 && (
              <ul className="issues-list">
                {issues.look.slice(0, SHOWN).map((g) => {
                  const { text, where } = describeIssue(g.newest);
                  return (
                    <li key={g.key}>
                      <IssueLink event={g.newest} className="issue">
                        <span className="dot attention" aria-hidden="true" />
                        <span className="issue-main">
                          <span className="issue-text">{text}</span>
                          <span className="issue-where meta">{[where, formatWhen(g.newest.at)].filter(Boolean).join(" · ")}</span>
                        </span>
                        {g.count > 1 && <span className="pill small issue-count">×{g.count}</span>}
                      </IssueLink>
                    </li>
                  );
                })}
              </ul>
            )}
            {sub && <p className="issues-sub">{sub}</p>}
            {issues.carriedOn.length > 0 && (
              <ul className="issues-list">
                {issues.carriedOn.slice(0, SHOWN).map((g) => (
                  <li key={g.key}>
                    <IssueLink event={g.newest} className="issue-quiet">
                      <span className="dot" aria-hidden="true" />
                      <span className="issue-quiet-text">
                        {[carriedOnLine(g), "carried on", formatWhen(g.newest.at)].join(" · ")}
                      </span>
                    </IssueLink>
                  </li>
                ))}
              </ul>
            )}
            {hidden > 0 && <p className="issues-sub">and {hidden} more</p>}
            {query.data?.capped && <p className="issues-sub">Counting the newest {ISSUES_LIMIT} of each level.</p>}
          </>
        )}
      </Rise>
    </section>
  );
}

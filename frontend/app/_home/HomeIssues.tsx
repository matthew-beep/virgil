"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

import { useIssues } from "@/hooks/useIssues";
import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import type { EventOut, Turn } from "@/lib/api";

import Card, { type CardWash } from "@/components/ui/Card";
import Pill from "@/components/ui/Pill";
import Skeleton from "@/components/ui/Skeleton";
import { formatWhen } from "@/lib/format/formatWhen";
import { carriedOnLine, describeIssue, groupIssues, headline } from "./issues";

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
// `turnsPending`: the turns haven't loaded yet. Until they have, an error whose
// turn went on to finish would count as needing a look, so wait for both.
export default function HomeIssues({ feed, turns, turnsPending }: { feed: MonitorFeed; turns: Turn[]; turnsPending: boolean }) {
  // Fixed while Home is open, so the query key holds still.
  const [since] = useState(() => new Date(Date.now() - DAYS * 86_400_000).toISOString());
  const query = useIssues(since);

  // A new warning or error on the feed (or a reconnect): fetch again.
  const { refetch } = query;
  // The newest one's id, not a count: once the feed's buffer is full, a new
  // warning pushes an old one out and the count holds still.
  let loud: string | number | undefined;
  for (let i = feed.events.length - 1; i >= 0; i--) {
    if (feed.events[i].level !== "info") {
      loud = feed.events[i].id;
      break;
    }
  }
  const signature = `${feed.epoch}:${loud ?? ""}`;
  // Not on mount: the query has just fetched. The epoch only goes up, so the
  // signature never comes back to this.
  const atMount = useRef(signature);
  useEffect(() => {
    if (signature === atMount.current) return;
    void refetch();
  }, [signature, refetch]);

  const pending = query.isPending || turnsPending;
  const issues = useMemo(() => groupIssues(query.data?.events ?? [], turns), [query.data, turns]);
  const { title, sub } = headline(issues);
  const hidden = [issues.look, issues.carriedOn]
    .flatMap((groups) => groups.slice(SHOWN))
    .reduce((n, g) => n + g.count, 0);

  const issuesWash: CardWash | undefined =
    pending || query.isError ? undefined : issues.look.length > 0 ? "attention" : undefined;

  return (
    <section className="section" aria-labelledby="issues">
      <Card className="issues-card" wash={issuesWash}>
        <div className="card-head compact">
          <div className="card-head-text">
            <h2 className="card-title" id="issues">
              Issues
            </h2>
            {!pending && !query.isError && <p className="issues-headline">{title}</p>}
          </div>
          {!pending && !query.isError && issues.look.length > 0 && (
            <Link
              className="ask-virgil-inline"
              href={`/c/new?ask=${encodeURIComponent(`Help me triage the ${issues.look.length} ${issues.look.length === 1 ? "issue" : "issues"} showing on Home.`)}`}
            >
              Ask Virgil
            </Link>
          )}
        </div>
        {pending ? (
          <div className="issues-list" aria-busy="true">
            <span className="visually-hidden">Looking for issues…</span>
            {[70, 52].map((w) => (
              <div key={w} className="issue-skeleton" aria-hidden="true">
                <Skeleton width={`${w}%`} height={12} />
                <Skeleton width="38%" height={10} />
              </div>
            ))}
          </div>
        ) : query.isError ? (
          <p className="server-empty">Couldn&apos;t load them: {query.error.message}</p>
        ) : (
          <>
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
                        {g.count > 1 && <Pill className="small issue-count">×{g.count}</Pill>}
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
            {query.data?.capped && <p className="issues-sub">Showing the most recent issues.</p>}
          </>
        )}
      </Card>
    </section>
  );
}

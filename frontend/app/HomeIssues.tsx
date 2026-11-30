"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { useIssues } from "@/hooks/useIssues";
import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import type { Turn } from "@/lib/api";

import { formatWhen } from "./formatWhen";
import { cleanLine, describeIssue, groupIssues, headline } from "./issues";
import Rise from "./Rise";

const DAYS = 7;
// Groups shown; the rest are counted under them.
const SHOWN = 4;

// Home's issues box: what went wrong in the last week, grouped, with the
// newest of each kind. Quiet when nothing did.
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

  const groups = useMemo(() => groupIssues(query.data?.events ?? [], turns), [query.data, turns]);
  const clean = cleanLine(groups);
  const shown = groups.slice(0, SHOWN);
  const hidden = groups.slice(SHOWN).reduce((n, g) => n + g.count, 0);

  return (
    <section className="section" aria-labelledby="issues">
      <div className="section-head">
        <h2 className="section-title" id="issues">
          Issues
        </h2>
        <span className="status-line">LAST {DAYS} DAYS</span>
      </div>
      <Rise className="card issues-card">
        {query.isPending ? (
          <p className="server-empty">Looking…</p>
        ) : query.isError ? (
          <p className="server-empty">Couldn&apos;t load them: {query.error.message}</p>
        ) : (
          <>
            <p className={`issues-headline${groups.length ? "" : " clear"}`}>{headline(groups)}</p>
            {shown.length > 0 && (
              <ul className="issues-list">
                {shown.map((g) => {
                  const { text, where } = describeIssue(g.newest, g.recovered);
                  const body = (
                    <>
                      <span className={`dot ${g.recovered ? "warning" : "attention"}`} aria-hidden="true" />
                      <span className="issue-main">
                        <span className="issue-text">{text}</span>
                        <span className="issue-where meta">
                          {[where, formatWhen(g.newest.at)].filter(Boolean).join(" · ")}
                        </span>
                      </span>
                      {g.count > 1 && <span className="pill small issue-count">×{g.count}</span>}
                    </>
                  );
                  return (
                    <li key={g.key}>
                      {g.newest.job_id ? (
                        <Link className="issue" href={`/jobs/${g.newest.job_id}`}>
                          {body}
                        </Link>
                      ) : (
                        <div className="issue">{body}</div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            {hidden > 0 && <p className="meta issues-more">and {hidden} more of other kinds</p>}
            {query.data?.capped && <p className="meta issues-more">Showing the newest {500} of each level.</p>}
            {clean && <p className="issues-clean">{clean}</p>}
          </>
        )}
      </Rise>
    </section>
  );
}

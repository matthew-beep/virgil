"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo } from "react";

import { useConversations } from "@/hooks/useConversations";
import { useMonitorFeed, type FeedLine } from "@/hooks/useMonitorFeed";
import { useTimeline } from "@/hooks/useTurns";

import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Rise from "@/components/ui/Rise";
import { formatWhen } from "@/lib/format/formatWhen";
import { highlightOf } from "@/lib/format/serverFormat";
import LogOutput from "./LogOutput";

// Every server line, live: what the system said while Virgil worked (Monitor
// §13.1). ?turn={id} marks that turn's lines without hiding the rest, and brings
// in its older lines from its timeline when they've left the buffer.
export default function LogsView() {
  const feed = useMonitorFeed();
  const params = useSearchParams();
  const router = useRouter();
  const turn = params.get("turn");
  const timeline = useTimeline(turn).data;
  const highlight = highlightOf(turn, timeline?.request_id);
  const title = useConversations().data?.find((c) => c.id === timeline?.conversation_id)?.title;

  // The turn's lines as the feed spells them, numbered below the feed's own.
  const extra = useMemo<FeedLine[]>(() => {
    if (!timeline || !turn) return [];
    const hex = turn.replace(/-/g, "");
    return timeline.entries
      .filter((e) => e.source === "line")
      .map((e, i) => {
        const data = e.data as { message?: string; exc?: string | null };
        return {
          type: "log" as const,
          seq: -1_000_000 + i,
          at: e.at,
          level: e.level.toUpperCase() as "INFO" | "WARNING" | "ERROR" | "CRITICAL",
          logger: e.kind,
          request_id: timeline.request_id,
          job_id: hex,
          message: data.message ?? "",
          exc: data.exc ?? null,
        };
      });
  }, [timeline, turn]);

  return (
    <div className="stage logs-page">
      <Rise className="screen-head logs-head">
        <div className="screen-head-text">
          <Link className="btn logs-back" href="/">
            <svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
              <path d="M7.5 2.5L4 6l3.5 3.5" />
            </svg>
            Home
          </Link>
          <h1 className="screen-title">Server logs</h1>
        </div>
        <span className="status-line">
          {feed.connected ? (
            <>
              <span className="live-dot" aria-hidden="true" />
              LIVE
            </>
          ) : (
            "CONNECTING"
          )}
        </span>
      </Rise>

      {turn && (
        <Rise className="logs-marked">
          <span className="logs-marked-band" aria-hidden="true" />
          <span className="logs-marked-text">
            Marked: the lines of <strong>{title ?? "this turn"}</strong>
            {timeline && ` (${formatWhen(timeline.created_at)})`}. Everything else stays in place around them.
          </span>
          <Link className="btn" href={`/?turn=${encodeURIComponent(turn)}`}>
            Back to its details
          </Link>
          <Button onClick={() => router.replace("/logs", { scroll: false })}>
            Clear
          </Button>
        </Rise>
      )}

      <Card className="logs-card">
        <LogOutput
          key={turn ?? "all"}
          feed={feed}
          highlight={highlight}
          mark
          extra={extra}
          onPick={(jobId) => router.replace(`/logs?turn=${encodeURIComponent(jobId)}`, { scroll: false })}
        />
      </Card>
    </div>
  );
}

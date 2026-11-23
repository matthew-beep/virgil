"use client";

import { useEffect } from "react";

import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import { useTurns } from "@/hooks/useTurns";
import type { Turn } from "@/lib/api";

import { liveLabel } from "./liveLabel";
import { seconds, when } from "./serverFormat";

// The Server sheet's Turns tab (docs/specs/Monitor.md §10, §13): recent turns
// across every conversation, newest first, each with what it ran and how long
// it took. Picking one opens the turn view beside the list.
export default function ServerTurns({
  feed,
  focus,
  onPick,
}: {
  feed: MonitorFeed;
  focus: string | null;
  onPick: (jobId: string) => void;
}) {
  const query = useTurns();

  // A turn started or ended (or the feed reconnected): the list changed.
  const { refetch } = query;
  const runningIds = feed.running.map((j) => j.job_id).join();
  useEffect(() => {
    void refetch();
  }, [runningIds, feed.epoch, refetch]);

  const turns = query.data ?? [];
  return (
    <div className="output">
      <div className="output-scroll">
        {query.isPending ? (
          <p className="server-empty pad">Loading turns…</p>
        ) : query.isError ? (
          <p className="server-empty pad">Couldn&apos;t load turns: {query.error.message}</p>
        ) : turns.length ? (
          <ol className="turns">
            {turns.map((turn) => (
              <TurnRow
                key={turn.job_id}
                turn={turn}
                live={feed.running.find((j) => j.job_id === turn.job_id)}
                picked={focus === turn.job_id}
                onPick={onPick}
              />
            ))}
          </ol>
        ) : (
          <p className="server-empty pad">No turns yet.</p>
        )}
      </div>
      <footer className="sheet-foot meta">
        {turns.length} most recent · ttft is time to first token · tok/s is the reply&apos;s generation speed
      </footer>
    </div>
  );
}

function TurnRow({
  turn,
  live,
  picked,
  onPick,
}: {
  turn: Turn;
  live?: MonitorFeed["running"][number];
  picked: boolean;
  onPick: (jobId: string) => void;
}) {
  const running = turn.status === "running";
  const tone = turn.status === "done" ? "done" : running ? "" : "attention";
  return (
    <li>
      <button type="button" className={`turn-row${picked ? " picked" : ""}`} aria-pressed={picked} onClick={() => onPick(turn.job_id)}>
        <span className="turn-status">
          {running ? <span className="trace-pulse small" aria-label="Running" /> : <span className={`dot ${tone}`} title={turn.status} />}
        </span>
        <span className="turn-main">
          <span className="turn-question">{turn.question ?? turn.conversation_title ?? turn.type}</span>
          <span className="turn-ran">
            {running && live ? (
              <span className="turn-now">{liveLabel(live.steps, live.status)}</span>
            ) : (
              <>
                {turn.agents.length === 0 && turn.tools.length === 0 && <span className="turn-plain">answered directly</span>}
                {turn.agents.map((a) => (
                  <span key={a} className="trace-chip">
                    {a}
                  </span>
                ))}
                {turn.tools.map((t, i) => (
                  <span key={i} className={`turn-tool${t.ok ? "" : " failed"}`} title={`${t.agent ?? ""} · ${t.latency_ms} ms${t.ok ? "" : " · failed"}`}>
                    {t.name}
                  </span>
                ))}
                {turn.status !== "done" && <span className={`pill small ${tone}`}>{turn.status}</span>}
              </>
            )}
          </span>
        </span>
        <span className="turn-numbers">
          <span>{turn.duration_ms !== null ? seconds(turn.duration_ms) : running ? "running" : "–"}</span>
          {turn.ttft_ms !== null && <span className="meta">ttft {seconds(turn.ttft_ms)}</span>}
          {turn.gen_per_sec !== null && <span className="meta">{turn.gen_per_sec.toFixed(0)} tok/s</span>}
        </span>
        <time className="turn-when meta" dateTime={turn.created_at}>
          {when(turn.created_at)}
        </time>
      </button>
    </li>
  );
}


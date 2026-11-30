"use client";

import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";

import type { Turn } from "@/lib/api";

import StageBar, { askedYou, ranSummary, stagesTotal } from "./jobs/StageBar";
import Rise from "./Rise";
import { seconds } from "./serverFormat";
import { formatWhen } from "./formatWhen";

// How many of the newest turns Home lists; the Server sheet's Turns tab has more.
const SHOWN = 6;

// Home's Turns: the newest turns, each with its stages as a bar and a tick
// where a call failed. Each opens its job page.
export default function HomeTurns({ query }: { query: UseQueryResult<Turn[]> }) {
  const turns = (query.data ?? []).slice(0, SHOWN);
  return (
    <section className="section home-turns" aria-labelledby="turns">
      <div className="section-head">
        <h2 className="section-title" id="turns">
          Turns
        </h2>
        <span className="home-turns-key status-line" aria-hidden="true">
          <span className="home-key agent" /> agent <span className="home-key decision" /> decision <span className="home-key reply" /> reply{" "}
          <span className="home-key fail" /> failed
        </span>
      </div>
      <Rise className="card home-turns-card">
        {query.isPending ? (
          <p className="server-empty">Loading turns…</p>
        ) : query.isError ? (
          <p className="server-empty">Couldn&apos;t load turns: {query.error.message}</p>
        ) : turns.length ? (
          <ol className="home-turn-list">
            {turns.map((turn) => (
              <li key={turn.job_id}>
                <Row turn={turn} />
              </li>
            ))}
          </ol>
        ) : (
          <p className="server-empty">No turns yet.</p>
        )}
      </Rise>
    </section>
  );
}

function Row({ turn }: { turn: Turn }) {
  const running = turn.status === "running";
  const asked = turn.status === "done" && askedYou(turn.stages);
  const tone = turn.status === "done" ? "done" : running ? "" : "attention";
  return (
    <Link className="home-turn" href={`/jobs/${turn.job_id}`}>
      <span className="home-turn-status">
        {running ? <span className="trace-pulse small" aria-label="Running" /> : <span className={`dot ${tone}`} title={turn.status} />}
      </span>
      <span className="home-turn-main">
        <span className="home-turn-title">
          {turn.conversation_title ? (
            <span className="home-turn-name">{turn.conversation_title}</span>
          ) : (
            // Its conversation was deleted; the turn's record stays.
            <span className="home-turn-name gone">{turn.conversation_id ? turn.question ?? "Untitled" : "Deleted conversation"}</span>
          )}
          {asked && <span className="pill small virgil">asked you</span>}
          {turn.status !== "done" && !running && <span className={`pill small ${tone}`}>{turn.status}</span>}
        </span>
        <span className="home-turn-ran meta">{running ? "running…" : ranSummary(turn.stages)}</span>
      </span>
      <span className="home-turn-bar">
        <StageBar stages={turn.stages} total={stagesTotal(turn.stages, turn.duration_ms)} />
      </span>
      <span className="home-turn-ms">{turn.duration_ms !== null ? seconds(turn.duration_ms) : running ? "…" : "–"}</span>
      <time className="home-turn-when meta" dateTime={turn.created_at}>
        {formatWhen(turn.created_at)}
      </time>
    </Link>
  );
}

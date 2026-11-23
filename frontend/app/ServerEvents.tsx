"use client";

import { memo, useEffect, useMemo, useRef, useState } from "react";

import { useEvents } from "@/hooks/useEvents";
import type { MonitorFeed } from "@/hooks/useMonitorFeed";
import type { EventOut } from "@/lib/api";

import { clock, levelTone } from "./ServerCard";

type Level = EventOut["level"];

// The Server sheet's Events tab (docs/specs/Monitor.md §13): the event log,
// newest first, from Postgres, with live events from Home's feed on top.
// Kind chips are built from the kinds seen; "Load older" pages back.
export default function ServerEvents({ feed }: { feed: MonitorFeed }) {
  const [kinds, setKinds] = useState<Set<string>>(new Set());
  const [level, setLevel] = useState<Level | undefined>();
  const [typed, setTyped] = useState("");
  const text = useDebounced(typed.trim(), 300);

  const filters = useMemo(
    () => ({ kind: kinds.size ? [...kinds].sort() : undefined, level, text: text || undefined }),
    [kinds, level, text],
  );
  const query = useEvents(filters);

  // Each reconnect or gap: live events were missed, so fetch again.
  const { refetch } = query;
  const firstEpoch = useRef(feed.epoch);
  useEffect(() => {
    if (feed.epoch !== firstEpoch.current) void refetch();
  }, [feed.epoch, refetch]);

  const events = useMemo(() => {
    const byId = new Map<string, EventOut>();
    for (const page of query.data?.pages ?? []) for (const e of page.events) byId.set(e.id, e);
    // Live ones the fetch didn't have yet. Matched here as the server would.
    if (query.data) for (const e of feed.events) if (!byId.has(e.id) && matches(e, filters)) byId.set(e.id, e);
    // uuid7s sort by time.
    return [...byId.values()].sort((a, b) => (a.id < b.id ? 1 : -1));
  }, [query.data, feed.events, filters]);

  // Every kind seen since the sheet opened, so a chip doesn't vanish when picking
  // another narrows the list.
  const seen = useRef(new Set<string>());
  for (const e of [...events, ...feed.events]) seen.current.add(e.kind);
  const allKinds = [...seen.current].sort();

  const toggleKind = (kind: string) =>
    setKinds((s) => {
      const next = new Set(s);
      if (next.has(kind)) next.delete(kind);
      else next.add(kind);
      return next;
    });

  return (
    <div className="output">
      <div className="sheet-toolbar">
        {(["warning", "error"] as const).map((l) => (
          <button key={l} type="button" className="chip" aria-pressed={level === l} onClick={() => setLevel((cur) => (cur === l ? undefined : l))}>
            {l}s
          </button>
        ))}
        <input className="sheet-search" type="search" placeholder="Search event data" value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Search event data" />
      </div>
      {allKinds.length > 0 && (
        <div className="sheet-toolbar kinds" aria-label="Kinds">
          {allKinds.map((kind) => (
            <button key={kind} type="button" className="chip" aria-pressed={kinds.has(kind)} onClick={() => toggleKind(kind)}>
              {kind}
            </button>
          ))}
          {kinds.size > 0 && (
            <button type="button" className="chip clear" onClick={() => setKinds(new Set())}>
              all kinds
            </button>
          )}
        </div>
      )}

      <div className="output-scroll">
        {query.isPending ? (
          <p className="server-empty pad">Loading events…</p>
        ) : query.isError ? (
          <p className="server-empty pad">Couldn&apos;t load events: {query.error.message}</p>
        ) : events.length ? (
          <ol className="output-lines">
            {events.map((event) => (
              <EventRow key={event.id} event={event} />
            ))}
          </ol>
        ) : (
          <p className="server-empty pad">No events match.</p>
        )}
        {query.hasNextPage && (
          <div className="sheet-more">
            <button type="button" className="btn" disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
              {query.isFetchingNextPage ? "Loading…" : "Load older"}
            </button>
          </div>
        )}
      </div>

      <footer className="sheet-foot meta">
        {events.length.toLocaleString()} {events.length === 1 ? "event" : "events"}
        {query.hasNextPage ? " loaded, more further back" : ""} · newest first
      </footer>
    </div>
  );
}

// One event: the line, and its data opened underneath.
const EventRow = memo(function EventRow({ event }: { event: EventOut }) {
  const tone = levelTone(event.level);
  const ids = [event.job_id && `job ${event.job_id.slice(0, 8)}`, event.request_id && `req ${event.request_id.slice(0, 8)}`].filter(Boolean);
  return (
    <li className="ev-row">
      <details>
        <summary className={`out-line ${tone}`}>
          <time className="server-at" dateTime={event.at} title={new Date(event.at).toLocaleString()}>
            {when(event.at)}
          </time>
          <span className={`dot ${tone}`} title={event.level} />
          <span className="ev-kind">{event.kind}</span>
          <span className="ev-summary">{summarize(event.data)}</span>
          <span className="out-meta">
            {ids.map((id) => (
              <span key={id} className="out-id">
                {id}
              </span>
            ))}
          </span>
        </summary>
        <pre className="ev-data">{JSON.stringify({ id: event.id, ...event.data }, null, 2)}</pre>
      </details>
    </li>
  );
});

// The clock, with the date in front when it isn't today.
function when(iso: string): string {
  const at = new Date(iso);
  if (at.toDateString() === new Date().toDateString()) return clock(iso);
  return `${at.toLocaleDateString(undefined, { month: "short", day: "numeric" })} ${clock(iso)}`;
}

// The data's short fields, as `key=value`; long text (a traceback) stays in the details.
function summarize(data: Record<string, unknown>): string {
  return Object.entries(data)
    .filter(([, v]) => v !== null && v !== undefined && typeof v !== "object" && !(typeof v === "string" && v.length > 80))
    .slice(0, 6)
    .map(([k, v]) => `${k}=${typeof v === "number" && !Number.isInteger(v) ? v.toFixed(1) : v}`)
    .join("  ");
}

// The same test the server applies, for a live event arriving under filters.
function matches(event: EventOut, filters: { kind?: string[]; level?: Level; text?: string }): boolean {
  if (filters.kind && !filters.kind.includes(event.kind)) return false;
  if (filters.level && event.level !== filters.level) return false;
  if (filters.text && !JSON.stringify(event.data).toLowerCase().includes(filters.text.toLowerCase())) return false;
  return true;
}

function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

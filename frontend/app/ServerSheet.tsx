"use client";

import { Dialog } from "@base-ui/react/dialog";
import { Tabs } from "@base-ui/react/tabs";
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { MAX_LINES, type FeedLine, type MonitorFeed } from "@/hooks/useMonitorFeed";
import { useTimeline } from "@/hooks/useTurns";

import ServerEvents from "./ServerEvents";
import { clock, dashed, highlightOf, levelTone, type Highlight } from "./serverFormat";
import ServerTurns from "./ServerTurns";
import TurnView from "./TurnView";

export type SheetTab = "output" | "events" | "turns";

// The Server sheet (docs/specs/Monitor.md §13): everything the Home card
// summarizes, in full, over Home. It reads Home's feed, so opening it opens no
// second connection. Picking a turn (in Turns, or a job id on any line or
// event) opens the turn view beside the tab and dims everything else.
export default function ServerSheet({
  feed,
  open,
  onOpenChange,
  tab,
  onTab,
  focus,
  onFocus,
}: {
  feed: MonitorFeed;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tab: SheetTab;
  onTab: (tab: SheetTab) => void;
  // The picked turn's job id.
  focus: string | null;
  onFocus: (jobId: string | null) => void;
}) {
  const highlight = highlightOf(focus, useTimeline(focus).data?.request_id);

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="sheet-backdrop" />
        <Dialog.Popup className="sheet">
          <Tabs.Root className="sheet-tabs" value={tab} onValueChange={(v) => onTab(v as SheetTab)}>
            <header className="sheet-head">
              <Dialog.Title className="sheet-title">Server</Dialog.Title>
              <Tabs.List className="sheet-tab-list">
                <Tabs.Tab className="sheet-tab" value="output">
                  Output
                </Tabs.Tab>
                <Tabs.Tab className="sheet-tab" value="events">
                  Events
                </Tabs.Tab>
                <Tabs.Tab className="sheet-tab" value="turns">
                  Turns
                </Tabs.Tab>
              </Tabs.List>
              <span className="status-line">
                {feed.connected ? (
                  <>
                    <span className="live-dot" aria-hidden="true" />
                    LIVE
                  </>
                ) : (
                  "RECONNECTING"
                )}
              </span>
              <Dialog.Close className="btn sheet-close" aria-label="Close">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" />
                </svg>
              </Dialog.Close>
            </header>
            <div className={`sheet-body${focus ? " split" : ""}`}>
              <Tabs.Panel className="sheet-panel" value="output">
                <Output feed={feed} highlight={highlight} onPick={onFocus} />
              </Tabs.Panel>
              <Tabs.Panel className="sheet-panel" value="events">
                <ServerEvents feed={feed} highlight={highlight} onPick={onFocus} />
              </Tabs.Panel>
              <Tabs.Panel className="sheet-panel" value="turns">
                <ServerTurns feed={feed} focus={focus} onPick={onFocus} />
              </Tabs.Panel>
              {focus && <TurnView key={focus} jobId={focus} feed={feed} onClose={() => onFocus(null)} />}
            </div>
          </Tabs.Root>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

// ---- Output: the server's lines ----

// Which loggers each source chip covers. `virgil.events` repeats each event as
// a line, so it gets its own chip; everything that isn't ours is "libraries".
const SOURCES = [
  { id: "virgil", label: "virgil.*", title: "Virgil's own loggers" },
  { id: "libraries", label: "uvicorn + httpx", title: "uvicorn, httpx and any other library" },
  { id: "events", label: "events", title: "Each event-log row, as a line (virgil.events)" },
] as const;
type Source = (typeof SOURCES)[number]["id"];

function sourceOf(logger: string): Source {
  if (logger === "virgil.events") return "events";
  return logger === "virgil" || logger.startsWith("virgil.") ? "virgil" : "libraries";
}

// Close enough to the bottom to count as following along.
const FOLLOW_PX = 24;

type Level = "all" | "warn" | "error";
const LEVELS: { id: Level; label: string }[] = [
  { id: "all", label: "all levels" },
  { id: "warn", label: "warnings +" },
  { id: "error", label: "errors" },
];
const RANK: Record<string, number> = { DEBUG: 0, INFO: 0, WARNING: 1, ERROR: 2, CRITICAL: 2 };

// Home's own polling: folded, so the log reads as what happened (Monitor §13.1).
const QUIET = /^(GET|HEAD) \/api\/(jobs|events|health|conversations|model)\b\S* 2\d\d /;
function isQuiet(line: FeedLine): boolean {
  return line.type === "log" && line.logger === "virgil.http" && QUIET.test(line.message);
}

// A row of the list: a line, or a run of Home's own requests folded into one.
type Row = { kind: "line"; line: FeedLine } | { kind: "fold"; key: number; lines: FeedLine[] };

// The server's lines, live. In the Server sheet and on /logs. `mark` (on /logs)
// bands the highlighted turn's lines and leaves the rest as they are, rather
// than dimming them; `extra` are that turn's lines from its timeline, shown
// before the buffer when they've already left it.
export function Output({
  feed,
  highlight,
  onPick,
  mark = false,
  extra,
}: {
  feed: MonitorFeed;
  highlight: Highlight | null;
  onPick: (jobId: string) => void;
  mark?: boolean;
  extra?: FeedLine[];
}) {
  const [sources, setSources] = useState<Set<Source>>(() => new Set(SOURCES.map((s) => s.id)));
  const [level, setLevel] = useState<Level>("all");
  const [text, setText] = useState("");
  // Folds opened by hand, by the seq of their first line.
  const [unfolded, setUnfolded] = useState<Set<number>>(() => new Set());
  // Paused: the lines as they were, and how many had arrived by then.
  const [paused, setPaused] = useState<{ lines: FeedLine[]; received: number } | null>(null);
  const scroller = useRef<HTMLDivElement>(null);

  const base = paused?.lines ?? feed.lines;
  const lines = useMemo(() => {
    if (!extra?.length) return base;
    const first = base.find((l) => l.type === "log");
    // Times come in two spellings (the feed's and the timeline's): compare as times.
    const start = first && first.type === "log" ? Date.parse(first.at) : Infinity;
    const older = extra.filter((l) => l.type === "log" && Date.parse(l.at) < start);
    return [...older, ...base];
  }, [base, extra]);
  const waiting = paused ? feed.received - paused.received : 0;
  const shown = useMemo(() => {
    const needle = text.trim().toLowerCase();
    const min = { all: 0, warn: 1, error: 2 }[level];
    return lines.filter((line) => {
      if (line.type === "gap") return true;
      if (!sources.has(sourceOf(line.logger))) return false;
      if ((RANK[line.level] ?? 0) < min) return false;
      return !needle || line.message.toLowerCase().includes(needle) || line.logger.includes(needle) || !!line.exc?.toLowerCase().includes(needle);
    });
  }, [lines, sources, level, text]);

  // Runs of two or more of Home's own requests fold into one row.
  const rows = useMemo(() => {
    const out: Row[] = [];
    let run: FeedLine[] = [];
    const flush = () => {
      if (run.length > 1) out.push({ kind: "fold", key: run[0].seq, lines: run });
      else run.forEach((line) => out.push({ kind: "line", line }));
      run = [];
    };
    for (const line of shown) {
      if (isQuiet(line)) run.push(line);
      else {
        flush();
        out.push({ kind: "line", line });
      }
    }
    flush();
    return out;
  }, [shown]);

  // Arriving at a marked turn: stop following, and bring its first line into view.
  const shownMark = useRef(false);
  useEffect(() => {
    if (!mark || !highlight || shownMark.current) return;
    const el = scroller.current?.querySelector(".out-line.marked");
    if (!el) return;
    shownMark.current = true;
    setPaused({ lines: feed.lines, received: feed.received });
    el.scrollIntoView({ block: "center" });
  }, [mark, highlight, rows, feed.lines, feed.received]);

  // Following: keep the newest line in view as lines arrive.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && !paused) el.scrollTop = el.scrollHeight;
  }, [shown, paused]);

  const pause = () => setPaused({ lines: feed.lines, received: feed.received });
  const resume = () => setPaused(null);
  // Scrolling up to read pauses, so lines don't move under you.
  const onScroll = () => {
    const el = scroller.current;
    if (!el || paused) return;
    if (el.scrollHeight - el.scrollTop - el.clientHeight > FOLLOW_PX) pause();
  };

  const toggle = (id: Source) =>
    setSources((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="output">
      <div className="sheet-toolbar">
        {SOURCES.map((s) => (
          <button key={s.id} type="button" className="chip" aria-pressed={sources.has(s.id)} title={s.title} onClick={() => toggle(s.id)}>
            {s.label}
          </button>
        ))}
        <span className="output-levels" role="group" aria-label="Level">
          {LEVELS.map((l) => (
            <button key={l.id} type="button" className="chip" aria-pressed={level === l.id} onClick={() => setLevel(l.id)}>
              {l.label}
            </button>
          ))}
        </span>
        <input className="sheet-search" type="search" placeholder="Filter lines" value={text} onChange={(e) => setText(e.target.value)} aria-label="Filter lines" />
        <button type="button" className="btn" onClick={paused ? resume : pause}>
          {paused ? "Resume" : "Pause"}
        </button>
      </div>

      <div className="output-scroll" ref={scroller} onScroll={onScroll}>
        {rows.length ? (
          <ol className="output-lines">
            {rows.map((row) => {
              if (row.kind === "line") return <OutputLine key={row.line.seq} line={row.line} tone={toneOf(row.line, highlight, mark)} onPick={onPick} />;
              const open = unfolded.has(row.key);
              const toggle = () =>
                setUnfolded((u) => {
                  const next = new Set(u);
                  if (open) next.delete(row.key);
                  else next.add(row.key);
                  return next;
                });
              return (
                <li key={`fold-${row.key}`} className="out-fold-wrap">
                  <button type="button" className="out-fold" aria-expanded={open} onClick={toggle}>
                    {row.lines.length} of Home&apos;s own requests {open ? "· fold" : "(GET /api/jobs, /api/events …) · show"}
                  </button>
                  {open && (
                    <ol className="output-lines">
                      {row.lines.map((line) => (
                        <OutputLine key={line.seq} line={line} tone={toneOf(line, highlight, mark)} onPick={onPick} />
                      ))}
                    </ol>
                  )}
                </li>
              );
            })}
          </ol>
        ) : (
          <p className="server-empty">{lines.length ? "No lines match." : "Nothing logged yet."}</p>
        )}
      </div>

      {paused && (
        <button type="button" className="output-waiting" onClick={resume}>
          {waiting ? `${waiting.toLocaleString()} new ${waiting === 1 ? "line" : "lines"} waiting` : "Paused"} · follow
        </button>
      )}

      <footer className="sheet-foot meta">
        {feed.lines.length.toLocaleString()} / {MAX_LINES.toLocaleString()} lines in the buffer · kept 7 days · Python logging
        only: print() and the reload watcher aren&apos;t captured
      </footer>
    </div>
  );
}

// Memoized: a new line re-renders only itself, not the thousand before it.
const OutputLine = memo(function OutputLine({
  line,
  tone: mode,
  onPick,
}: {
  line: FeedLine;
  // "dim": another turn is picked (the sheet); "marked": this line is the
  // marked turn's (/logs).
  tone: "" | "dim" | "marked";
  onPick: (jobId: string) => void;
}) {
  if (line.type === "gap") {
    return (
      <li className="out-line gap">
        {line.dropped} {line.dropped === 1 ? "message" : "messages"} missed: this page fell behind
      </li>
    );
  }
  const tone = levelTone(line.level);
  const jobId = line.job_id;
  return (
    <li className={`out-line ${tone}${mode ? ` ${mode}` : ""}`}>
      <time className="server-at" dateTime={line.at}>
        {clock(line.at)}
      </time>
      <span className={`dot ${tone}`} title={line.level} />
      <div className="out-body">
        <span className="out-message">
          {sourceOf(line.logger) === "events" && <span className="out-tag">event</span>}
          {line.message}
        </span>
        {line.exc && (
          <details className="out-exc">
            <summary>Traceback</summary>
            <pre>{line.exc}</pre>
          </details>
        )}
      </div>
      <span className="out-meta">
        {line.request_id && <span className="out-id">req {line.request_id.slice(0, 8)}</span>}
        {jobId && (
          <button type="button" className="out-id pick" title="Open this turn" onClick={() => onPick(dashed(jobId))}>
            job {jobId.slice(0, 8)}
          </button>
        )}
        <span className="server-logger">{line.logger}</span>
      </span>
    </li>
  );
});

function toneOf(line: FeedLine, h: Highlight | null, mark: boolean): "" | "dim" | "marked" {
  if (!h) return "";
  const mine = ofTurn(line, h);
  if (mark) return mine && line.type !== "gap" ? "marked" : "";
  return mine ? "" : "dim";
}

// A line of the picked turn: its job's, or the request's that started it.
function ofTurn(line: FeedLine, h: Highlight): boolean {
  if (line.type === "gap") return true;
  return line.job_id === h.hex || (h.request !== null && line.request_id === h.request);
}

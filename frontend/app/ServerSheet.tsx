"use client";

import { Dialog } from "@base-ui/react/dialog";
import { Tabs } from "@base-ui/react/tabs";
import { memo, useLayoutEffect, useMemo, useRef, useState } from "react";

import { MAX_LINES, type FeedLine, type MonitorFeed } from "@/hooks/useMonitorFeed";

import { clock, levelTone } from "./ServerCard";
import ServerEvents from "./ServerEvents";

export type SheetTab = "output" | "events";

// The Server sheet (docs/specs/Monitor.md §13): everything the Home card
// summarizes, in full, over Home. It reads Home's feed, so opening it opens no
// second connection.
export default function ServerSheet({
  feed,
  open,
  onOpenChange,
}: {
  feed: MonitorFeed;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [tab, setTab] = useState<SheetTab>("output");

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="sheet-backdrop" />
        <Dialog.Popup className="sheet">
          <Tabs.Root className="sheet-tabs" value={tab} onValueChange={(v) => setTab(v as SheetTab)}>
            <header className="sheet-head">
              <Dialog.Title className="sheet-title">Server</Dialog.Title>
              <Tabs.List className="sheet-tab-list">
                <Tabs.Tab className="sheet-tab" value="output">
                  Output
                </Tabs.Tab>
                <Tabs.Tab className="sheet-tab" value="events">
                  Events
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
            <Tabs.Panel className="sheet-panel" value="output">
              <Output feed={feed} />
            </Tabs.Panel>
            <Tabs.Panel className="sheet-panel" value="events">
              <ServerEvents feed={feed} />
            </Tabs.Panel>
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

function Output({ feed }: { feed: MonitorFeed }) {
  const [sources, setSources] = useState<Set<Source>>(() => new Set(SOURCES.map((s) => s.id)));
  const [problemsOnly, setProblemsOnly] = useState(false);
  const [text, setText] = useState("");
  // Paused: the lines as they were, and how many had arrived by then.
  const [paused, setPaused] = useState<{ lines: FeedLine[]; received: number } | null>(null);
  const scroller = useRef<HTMLDivElement>(null);

  const lines = paused?.lines ?? feed.lines;
  const waiting = paused ? feed.received - paused.received : 0;
  const shown = useMemo(() => {
    const needle = text.trim().toLowerCase();
    return lines.filter((line) => {
      if (line.type === "gap") return true;
      if (!sources.has(sourceOf(line.logger))) return false;
      if (problemsOnly && levelTone(line.level) === "") return false;
      return !needle || line.message.toLowerCase().includes(needle) || line.logger.includes(needle) || !!line.exc?.toLowerCase().includes(needle);
    });
  }, [lines, sources, problemsOnly, text]);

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
        <button type="button" className="chip" aria-pressed={problemsOnly} onClick={() => setProblemsOnly((p) => !p)}>
          warnings + errors
        </button>
        <input className="sheet-search" type="search" placeholder="Filter lines" value={text} onChange={(e) => setText(e.target.value)} aria-label="Filter lines" />
        <button type="button" className="btn" onClick={paused ? resume : pause}>
          {paused ? "Resume" : "Pause"}
        </button>
      </div>

      <div className="output-scroll" ref={scroller} onScroll={onScroll}>
        {shown.length ? (
          <ol className="output-lines">
            {shown.map((line) => (
              <OutputLine key={line.seq} line={line} />
            ))}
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
        {feed.lines.length.toLocaleString()} / {MAX_LINES.toLocaleString()} lines · Python logging only: print() and the
        reload watcher aren&apos;t captured
      </footer>
    </div>
  );
}

// Memoized: a new line re-renders only itself, not the thousand before it.
const OutputLine = memo(function OutputLine({ line }: { line: FeedLine }) {
  if (line.type === "gap") {
    return (
      <li className="out-line gap">
        {line.dropped} {line.dropped === 1 ? "message" : "messages"} missed: this page fell behind
      </li>
    );
  }
  const tone = levelTone(line.level);
  const ids = [line.request_id && `req ${line.request_id.slice(0, 8)}`, line.job_id && `job ${line.job_id.slice(0, 8)}`].filter(Boolean);
  return (
    <li className={`out-line ${tone}`}>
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
        {ids.map((id) => (
          <span key={id} className="out-id">
            {id}
          </span>
        ))}
        <span className="server-logger">{line.logger}</span>
      </span>
    </li>
  );
});

"use client";

import { useEffect, useReducer } from "react";

import {
  streamMonitor,
  type MonitorEvent,
  type MonitorGap,
  type MonitorLog,
  type MonitorMessage,
  type MonitorStep,
} from "@/lib/api";

import { useApi } from "./ApiProvider";
import type { DecisionStep, TurnStep } from "./useChat";

// What the server keeps too (monitor.py's buffer), so a replay fills it exactly.
export const MAX_LINES = 1_000;
// Live events since the page opened; older ones come from GET /api/events.
const MAX_EVENTS = 500;

// A reply (or any job) running right now, with its steps so far.
export type RunningJob = {
  job_id: string;
  conversation_id: string | null;
  job_type: string;
  steps: TurnStep[];
  // The job's own word before its first step ("Summarizing conversation…").
  status?: string;
};

// A gap stays in the lines where it happened, as "N missed". `seq` numbers
// every line this page has received, so a row keeps its key as old ones drop off.
export type FeedLine = (MonitorLog | MonitorGap) & { seq: number };

export type MonitorFeed = {
  connected: boolean;
  lines: FeedLine[];
  // The last line's seq: lines received so far, replays included.
  received: number;
  // Newest last.
  events: MonitorEvent[];
  running: RunningJob[];
  // Goes up on each (re)connect and each gap: anything fetched alongside the
  // stream (the events list) should be fetched again, since messages were missed.
  epoch: number;
};

const EMPTY: MonitorFeed = { connected: false, lines: [], received: 0, events: [], running: [], epoch: 0 };

// What the reducer takes: stream messages, plus the connection coming and going.
type Input = MonitorMessage | { type: "open" } | { type: "drop" };

// The Home dashboard's live feed (docs/specs/Monitor.md §4, §14 step 6): one
// Monitor stream on every topic, open while the page is mounted and the tab
// visible. Leaving Home or hiding the tab closes it; coming back reconnects,
// and the replay (the buffered lines, running jobs and their steps) fills it in.
// The sidebar's `job` stream (useJobFeed) is separate and stays open.
export function useMonitorFeed(): MonitorFeed {
  const api = useApi();
  const [feed, dispatch] = useReducer(reduceAll, EMPTY);

  useEffect(() => {
    let controller: AbortController | null = null;
    // Lines can arrive by the hundred (the replay, a busy turn): render once a frame.
    let pending: Input[] = [];
    let frame: number | null = null;
    const push = (input: Input) => {
      pending.push(input);
      frame ??= requestAnimationFrame(() => {
        frame = null;
        const batch = pending;
        pending = [];
        dispatch(batch);
      });
    };

    const open = () => {
      if (controller) return;
      const c = new AbortController();
      controller = c;
      void (async () => {
        try {
          for await (const message of streamMonitor(api, ["log", "event", "step", "job"], {
            signal: c.signal,
            onOpen: () => push({ type: "open" }),
            onDrop: () => push({ type: "drop" }),
          })) {
            push(message);
          }
        } catch {
          // Aborted: the tab was hidden or the page unmounted.
        }
      })();
    };

    const close = () => {
      controller?.abort();
      controller = null;
      push({ type: "drop" });
    };

    const onVisibility = () => (document.hidden ? close() : open());
    if (!document.hidden) open();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      controller?.abort();
      controller = null;
      if (frame !== null) cancelAnimationFrame(frame);
    };
  }, [api]);

  return feed;
}

function reduceAll(feed: MonitorFeed, batch: Input[]): MonitorFeed {
  const next = batch.reduce(reduce, feed);
  // Trimmed once per batch rather than per line.
  return next.lines.length > MAX_LINES ? { ...next, lines: next.lines.slice(-MAX_LINES) } : next;
}

function reduce(feed: MonitorFeed, input: Input): MonitorFeed {
  switch (input.type) {
    case "open":
      // The replay that follows is the whole buffer and every running job:
      // start from it rather than merging into what's here.
      return { ...feed, connected: true, lines: [], running: [], epoch: feed.epoch + 1 };
    case "drop":
      return feed.connected ? { ...feed, connected: false } : feed;
    case "log":
      return addLine(feed, input);
    case "gap":
      return { ...addLine(feed, input), epoch: feed.epoch + 1 };
    case "event":
      if (feed.events.some((e) => e.id === input.id)) return feed;
      return { ...feed, events: [...feed.events, input].slice(-MAX_EVENTS) };
    case "job":
      if (input.status !== "running") {
        return { ...feed, running: feed.running.filter((j) => j.job_id !== input.job_id) };
      }
      if (feed.running.some((j) => j.job_id === input.job_id)) return feed;
      return {
        ...feed,
        running: [
          ...feed.running,
          { job_id: input.job_id, conversation_id: input.conversation_id, job_type: input.job_type, steps: [] },
        ],
      };
    case "step":
      return { ...feed, running: applyStep(feed.running, input) };
  }
}

function addLine(feed: MonitorFeed, line: MonitorLog | MonitorGap): MonitorFeed {
  const seq = feed.received + 1;
  return { ...feed, lines: [...feed.lines, { ...line, seq }], received: seq };
}

function applyStep(running: RunningJob[], { job_id, conversation_id, event }: MonitorStep): RunningJob[] {
  // The job's own `job` message says when it ends; its terminal step changes nothing here.
  if (event.type === "done" || event.type === "error" || event.type === "cancelled") return running;
  const known = running.some((j) => j.job_id === job_id);
  // A step for a job not seen start (it began while a gap dropped its message).
  const jobs = known ? running : [...running, { job_id, conversation_id, job_type: "chat_reply", steps: [] }];
  return jobs.map((job) => {
    if (job.job_id !== job_id) return job;
    switch (event.type) {
      case "status":
        return { ...job, status: event.message };
      case "decision":
        return { ...job, status: undefined, steps: [...job.steps, { kind: "decision", decision: event.decision, latency_ms: event.latency_ms }] };
      case "agent_decision":
        return {
          ...job,
          status: undefined,
          steps: [...job.steps, { kind: "decision", decision: event.decision as DecisionStep["decision"], latency_ms: event.latency_ms }],
        };
      case "tool_call": {
        const { type: _, ...step } = event;
        return { ...job, status: undefined, steps: [...job.steps, { kind: "tool", ...step }] };
      }
      default:
        return job;
    }
  });
}

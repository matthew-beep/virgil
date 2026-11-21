import type { ApiClient } from "./client";
import { readSse, sleep } from "./jobs";

// Reconnect backoff: wait this long after a drop, doubling up to the max.
const RETRY_MIN_MS = 1_000;
const RETRY_MAX_MS = 10_000;

export type MonitorTopic = "log" | "event" | "step" | "job";

// A job started (`running`) or ended. Built by backend/app/monitor.py's job_message.
export type MonitorJob = {
  type: "job";
  at: string;
  job_id: string;
  user_id: string;
  conversation_id: string | null;
  job_type: string;
  status: "running" | "done" | "error" | "cancelled";
  progress: unknown;
};

// The other topics stay loose until a page shows them (the dashboard, Monitor §14 step 6).
export type MonitorMessage =
  | MonitorJob
  | { type: "log" | "event" | "step"; [field: string]: unknown }
  | { type: "gap"; dropped: number };

export type StreamMonitorOptions = {
  signal: AbortSignal;
  // Each time a connection opens. It starts with a replay (running jobs, the
  // buffered lines), so anything missed while away is covered from here.
  onOpen?: () => void;
  // A connection dropped; reconnecting follows.
  onDrop?: () => void;
};

// The Monitor's live messages for `topics` (GET /api/monitor/stream,
// backend/app/api/monitor.py), until `signal` aborts. Reconnects on its own,
// for as long as it's wanted: it's a background feed, not something a user waits on.
// No ids: a reconnect gets the replay again (docs/specs/Monitor.md §4, §11).
export async function* streamMonitor(
  api: ApiClient,
  topics: MonitorTopic[],
  { signal, onOpen, onDrop }: StreamMonitorOptions,
): AsyncGenerator<MonitorMessage> {
  let delay = RETRY_MIN_MS;
  while (true) {
    try {
      const res = await api.request(`/api/monitor/stream?topics=${topics.join(",")}`, { signal });
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
      delay = RETRY_MIN_MS;
      onOpen?.();
      for await (const message of readSse(res.body)) {
        yield { type: message.event, ...JSON.parse(message.data) } as MonitorMessage;
      }
    } catch (err) {
      if (signal.aborted) throw err;
    }
    onDrop?.();
    await sleep(delay, signal);
    delay = Math.min(delay * 2, RETRY_MAX_MS);
  }
}

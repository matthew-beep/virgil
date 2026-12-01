import { ApiError, ensureOk, NetworkError, type ApiClient } from "./client";
import type { ChatEvent } from "./index";

// Reconnect backoff: wait this long after the first failure, doubling up to the max.
const RETRY_MIN_MS = 1_000;
const RETRY_MAX_MS = 10_000;
// Give up once reconnecting has failed for this long.
const GIVE_UP_MS = 30_000;

// The server sent an event that isn't JSON. Retrying would get the same event
// again, so it's thrown rather than treated as a dropped connection.
export class StreamError extends Error {
  constructor() {
    super("The server sent a message that couldn't be read.");
    this.name = "StreamError";
  }
}

export type StreamJobOptions = {
  signal?: AbortSignal;
  // Called with true while reconnecting after a drop, false once connected again.
  onReconnecting?: (reconnecting: boolean) => void;
};

// Follow a job's events (GET /api/jobs/{id}/stream, backend/app/api/jobs.py)
// until `end`: the job's own events (thinking/token), then exactly one `done`,
// `error` or `cancelled`, then `end`. A first connection gets everything from
// the start of the job, so joining mid-reply shows the reply so far.
//
// Reconnects on its own: a failed connection, or one that closes before `end`,
// is retried with Last-Event-ID so the server sends only what was missed.
// Throws ApiError 404 at once (no such job), StreamError at once for an event
// that isn't JSON, NetworkError after GIVE_UP_MS of failed attempts, and the
// caller's AbortError if `signal` aborts.
//
// SSE is parsed here rather than with the browser's EventSource, so a React
// Native app can share this code (docs/specs/"Job Execution.md" §6).
export async function* streamJob(
  api: ApiClient,
  jobId: string,
  { signal, onReconnecting }: StreamJobOptions = {},
): AsyncGenerator<ChatEvent> {
  let lastId: string | undefined;
  let failingSince: number | undefined;
  let delay = RETRY_MIN_MS;
  while (true) {
    try {
      const res = await api.request(`/api/jobs/${encodeURIComponent(jobId)}/stream`, {
        signal,
        headers: lastId === undefined ? undefined : { "Last-Event-ID": lastId },
      });
      // No such job: retrying won't change that.
      if (res.status === 404) await ensureOk(res);
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
      failingSince = undefined;
      delay = RETRY_MIN_MS;
      onReconnecting?.(false);

      for await (const message of readSse(res.body)) {
        if (message.id !== undefined) lastId = message.id;
        let data: unknown;
        try {
          data = JSON.parse(message.data);
        } catch {
          throw new StreamError();
        }
        if (typeof data !== "object" || data === null || Array.isArray(data)) throw new StreamError();
        // The SSE event name is the type, whatever the payload holds.
        const event = { ...data, type: message.event } as ChatEvent;
        yield event;
        if (event.type === "end") return;
      }
      // Closed before `end`: a drop. Reconnect below.
    } catch (err) {
      if (signal?.aborted || err instanceof ApiError || err instanceof StreamError) throw err;
      // Anything else (unreachable, a 5xx, a broken stream) is worth retrying.
    }
    failingSince ??= Date.now();
    if (Date.now() - failingSince > GIVE_UP_MS) throw new NetworkError("unreachable");
    onReconnecting?.(true);
    await sleep(delay, signal);
    delay = Math.min(delay * 2, RETRY_MAX_MS);
  }
}

export type SseMessage = { id?: string; event: string; data: string };

// SSE messages from a response body. Each message is a block of `field: value`
// lines ending in a blank line; comment lines (the server's ": ping") are skipped.
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      // A read can end mid-message; keep the remainder for the next one.
      buffer += decoder.decode(value, { stream: true });
      let end;
      while ((end = buffer.indexOf("\n\n")) !== -1) {
        const message = parseBlock(buffer.slice(0, end));
        buffer = buffer.slice(end + 2);
        if (message) yield message;
      }
    }
  } finally {
    // Runs if the consumer stops early too (after `end`): closes the connection.
    reader.cancel().catch(() => {});
  }
}

function parseBlock(block: string): SseMessage | null {
  let id: string | undefined;
  let event = "message";
  const data: string[] = [];
  for (const raw of block.split("\n")) {
    const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "id") id = value;
    else if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  // A block with no data (a keepalive comment) isn't a message.
  return data.length ? { id, event, data: data.join("\n") } : null;
}

// setTimeout that rejects with the signal's AbortError if it aborts first.
export function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason);
    const onAbort = () => {
      clearTimeout(timer);
      reject(signal!.reason);
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

// Stop a running job. Resolves once it has saved what it had (or after ~5s);
// its stream then ends with `cancelled`. A job that already finished is a no-op.
// Throws ApiError 404 if there's no such job.
export function cancelJob(api: ApiClient, jobId: string): Promise<void> {
  return api.send(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
}

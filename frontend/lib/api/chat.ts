import { ensureOk, type ApiClient } from "./client";
import type { ChatEvent, ChatRequest } from "./index";

// Send a message and yield the reply's events as they arrive (backend/app/events.py):
// one `conversation` event if this started a new conversation, then thinking/token
// events, then exactly one `done` or `error`.
//
// The stream can stay open briefly after `done` (title generation); the iterator
// ends when it closes. Treat `done`/`error` as the end of the reply, and the
// iterator finishing as the end of the request.
//
// Throws ApiError for statuses sent before streaming (404, 422), NetworkError if
// the backend can't be reached, and the caller's AbortError if `signal` aborts.
export async function* streamChat(
  api: ApiClient,
  body: ChatRequest,
  signal?: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const res = await ensureOk(await api.request("/api/chat", { method: "POST", body, signal }));
  if (!res.body) throw new Error("Response has no body to stream");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      // NDJSON: one event per line. A read can end mid-line; keep the remainder.
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (line.trim()) yield JSON.parse(line) as ChatEvent;
      }
    }
    if (buffer.trim()) yield JSON.parse(buffer) as ChatEvent;
  } finally {
    // Runs if the consumer stops early too (break / return), releasing the stream.
    reader.releaseLock();
  }
}

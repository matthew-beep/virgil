import { ensureOk, type ApiClient } from "./client";
import type { DoneEvent } from "./index";
import { readSse, StreamError } from "./jobs";

// `fix`: the code that failed and its error. The reply is a corrected whole file.
export type PlaygroundRequest = { prompt: string; think: boolean; fix?: { code: string; error: string } };

export type PlaygroundEvent =
  | { type: "thinking"; content: string }
  | { type: "token"; content: string }
  | DoneEvent
  | { type: "error"; message: string }
  | { type: "end" };

// Generate one file of code (POST /api/playground, backend/app/api/playground.py).
// Nothing is saved and there's no job to reconnect to: the events come on this
// response, and aborting `signal` stops the model.
export async function* streamPlayground(
  api: ApiClient,
  body: PlaygroundRequest,
  signal?: AbortSignal,
): AsyncGenerator<PlaygroundEvent> {
  const res = await ensureOk(await api.request("/api/playground", { method: "POST", body, signal }));
  if (!res.body) throw new StreamError();
  for await (const message of readSse(res.body)) {
    let data: unknown;
    try {
      data = JSON.parse(message.data);
    } catch {
      throw new StreamError();
    }
    const event = { ...(data as object), type: message.event } as PlaygroundEvent;
    yield event;
    if (event.type === "end") return;
  }
}

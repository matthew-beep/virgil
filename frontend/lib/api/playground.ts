import { ensureOk, type ApiClient } from "./client";
import { readSse, StreamError } from "./jobs";

export type PlaygroundRequest = {
  prompt: string;
  think: boolean;
  files?: Record<string, string>;
  fix_error?: string;
};

export type PlaygroundBuildError = {
  file: string;
  line: number;
  col: number;
  message: string;
};

// One finished step of the pipeline (backend/app/agents/playground_pipeline.py).
export type PlaygroundStepEvent = {
  type: "step";
  op: "generate" | "continue" | "repair" | "write" | "edit" | "delete" | "build" | "run" | string;
  target: string;
  ok: boolean;
  meta?: string;
  error?: string;
  errors?: PlaygroundBuildError[];
  lines_added?: number;
  lines_removed?: number;
  tokens?: number;
  latency_ms?: number;
};

export type PlaygroundDoneEvent = {
  type: "done";
  total_ms: number;
  steps: number;
  gen_tokens: number;
  repairs: number;
  build_ok: boolean;
  run_ok: boolean;
  // Why it isn't running, when it isn't.
  problem: string | null;
  // The checker itself failed (Node or Chromium missing), not the code.
  infra: boolean;
  kind: "react" | "html" | "svg" | "markdown" | "code" | null;
  entry: string | null;
  files: Record<string, string>;
  edited_lines: Record<string, number[]>;
  // The checked React bundle the preview renders (null unless it built and ran).
  bundle: string | null;
};

export type PlaygroundEvent =
  | { type: "thinking"; content: string }
  | { type: "code_delta"; text: string }
  | PlaygroundStepEvent
  | { type: "file_sync"; files: Record<string, string>; edited_lines: Record<string, number[]> }
  | { type: "summary"; text: string }
  | PlaygroundDoneEvent
  | { type: "error"; message: string }
  | { type: "end" };

// Build, change or fix a small app (POST /api/playground).
// Stateless: the frontend keeps `files` in React state and sends it back on
// follow-up turns or runtime Fix requests.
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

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

export type PlaygroundStepEvent = {
  type: "step";
  op: "list_files" | "read_file" | "write_file" | "edit_file" | "delete_file" | "check_build" | string;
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
  auto_fixes: number;
  build_ok: boolean;
  files: Record<string, string>;
  edited_lines: Record<string, number[]>;
  bundle?: string | null;
};

export type PlaygroundEvent =
  | { type: "thinking"; content: string; latency_ms?: number }
  | PlaygroundStepEvent
  | { type: "file_sync"; files: Record<string, string>; edited_lines: Record<string, number[]> }
  | { type: "summary"; text: string }
  | PlaygroundDoneEvent
  | { type: "error"; message: string }
  | { type: "end" };

// Run coding_agent over a virtual multi-file workspace (POST /api/playground).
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

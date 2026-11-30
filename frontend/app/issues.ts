// Home's issues box: warnings and errors grouped into what they mean, each
// group with its newest example as a sentence. Canvas "Virgil — Events log
// refinement", boards C and E · Home.

import type { EventOut, Turn } from "@/lib/api";

import { summarize } from "./serverFormat";

type Data = Record<string, unknown>;

export type Category = {
  key: string;
  // Plural, for "No tool failures, …".
  label: string;
  matches: (e: EventOut) => boolean;
};

// A tool call the agent asked for but that wasn't run (over the per-step
// limit). It's told to ask again: not a failure. app/stages.py says the same.
const REFUSED = "Not run:";

const kindIn =
  (...kinds: string[]) =>
  (e: EventOut) =>
    kinds.includes(e.kind);

// In order of how much they matter. Anything else lands in "other".
export const CATEGORIES: Category[] = [
  { key: "turns", label: "failed turns", matches: kindIn("job.error", "job.orphaned", "job.status_save_failed") },
  { key: "replies", label: "lost replies", matches: kindIn("reply.empty", "reply.save_failed") },
  { key: "model", label: "model errors", matches: (e) => e.kind === "llm.call" },
  { key: "server", label: "server errors", matches: kindIn("http.error") },
  { key: "decisions", label: "failed decisions", matches: kindIn("decision.failed") },
  { key: "tools", label: "tool failures", matches: (e) => e.kind === "tool.call" },
  { key: "context", label: "dropped context", matches: kindIn("context.dropped", "summary.failed") },
  { key: "rejected", label: "rejected messages", matches: kindIn("chat.rejected") },
  { key: "titles", label: "failed titles", matches: kindIn("title.failed") },
];

export type IssueGroup = {
  key: string;
  label: string;
  count: number;
  newest: EventOut;
  // Every one of them was in a turn that still finished.
  recovered: boolean;
};

// Events that aren't problems: refused tool calls, and a cancel you asked for.
function isNoise(e: EventOut): boolean {
  const d = e.data as Data;
  if (e.kind === "tool.call") return typeof d.error === "string" && d.error.startsWith(REFUSED);
  return e.kind === "job.cancel_requested";
}

// `events` newest first. `turns` says how each event's turn ended, where known.
export function groupIssues(events: EventOut[], turns: Turn[]): IssueGroup[] {
  const ended = new Map(turns.map((t) => [t.job_id, t.status]));
  const groups = new Map<string, IssueGroup>();
  for (const e of events) {
    if (isNoise(e)) continue;
    const category = CATEGORIES.find((c) => c.matches(e)) ?? { key: "other", label: "other warnings" };
    const recovered = e.kind === "tool.call" && e.job_id !== null && ended.get(e.job_id) === "done";
    const group = groups.get(category.key);
    if (group) {
      group.count += 1;
      group.recovered &&= recovered;
    } else {
      groups.set(category.key, { key: category.key, label: category.label, count: 1, newest: e, recovered });
    }
  }
  const order = [...CATEGORIES.map((c) => c.key), "other"];
  return [...groups.values()].sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
}

// The box's headline.
export function headline(groups: IssueGroup[]): string {
  const total = groups.reduce((n, g) => n + g.count, 0);
  if (!total) return "Nothing went wrong.";
  const things = total === 1 ? "One thing" : `${total} things`;
  if (groups.every((g) => g.recovered)) return `${things} went wrong, and Virgil carried on.`;
  return `${things} went wrong.`;
}

// The categories with nothing in them, as one sentence.
export function cleanLine(groups: IssueGroup[]): string | null {
  const seen = new Set(groups.map((g) => g.key));
  const clean = CATEGORIES.filter((c) => !seen.has(c.key)).map((c) => c.label);
  if (!clean.length) return null;
  const list = clean.length > 1 ? `${clean.slice(0, -1).join(", ")} or ${clean.at(-1)}` : clean[0];
  return `No ${list}.`;
}

// One event as a sentence, and a line under it saying where.
export function describeIssue(e: EventOut, recovered: boolean): { text: string; where: string } {
  const d = e.data as Data;
  const s = (k: string) => (typeof d[k] === "string" ? (d[k] as string) : null);
  switch (e.kind) {
    case "tool.call":
      return {
        text: `${s("name") ?? "A tool"} failed: ${(s("error") ?? "no reason given").replace(/^WebError: /, "")}`,
        where: [s("agent"), recovered ? "kept going, and the turn finished" : null].filter(Boolean).join(" · "),
      };
    case "http.error":
      return { text: `${s("method") ?? ""} ${s("path") ?? ""} answered ${d.status ?? "an error"}`.trim(), where: "the backend" };
    case "job.orphaned":
    case "job.error":
      return { text: s("message") ?? s("error") ?? "A turn failed", where: "a turn" };
    case "chat.rejected":
      return { text: `A message was turned away: ${s("reason") ?? "no reason given"}`, where: `status ${d.status ?? "?"}` };
    case "decision.failed":
      return {
        text: s("error_type") === "ValidationError" ? "The decision form didn't parse" : `The decision call failed${s("error") ? `: ${s("error")}` : ""}`,
        where: "the reply went ahead with what was found",
      };
    case "llm.call":
      return { text: `A model call failed${s("error") ? `: ${s("error")}` : ""}`, where: s("name") ?? "" };
    case "title.failed":
      return { text: "A conversation's title couldn't be written", where: "it keeps its first words" };
    case "context.dropped":
      return { text: `${d.messages ?? "Some"} older messages were left out of a prompt`, where: "summarizing didn't make room" };
    default:
      return { text: e.kind, where: summarize(d) };
  }
}

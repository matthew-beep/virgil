// Home's issues tile: warnings and errors grouped into what they mean, split
// into what needs a look and what Virgil carried on from. Canvas "Virgil —
// Events log refinement", board G8 · Home (Tweak: issues).

import type { EventOut, Turn } from "@/lib/api";

import { summarize } from "@/lib/format/serverFormat";

type Data = Record<string, unknown>;

type Category = {
  key: string;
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
const CATEGORIES: Category[] = [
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
const ORDER = [...CATEGORIES.map((c) => c.key), "other"];

// Kinds that never stop a turn: the reply goes ahead without them.
const CARRIES_ON = new Set(["decision.failed", "context.dropped", "summary.failed", "title.failed"]);

export type IssueGroup = {
  key: string;
  // What went wrong, short: a tool's name, or the category's label.
  label: string;
  count: number;
  newest: EventOut;
  // Virgil carried on: the turn still finished, or the kind never stops one.
  carriedOn: boolean;
};

export type Issues = {
  // Each group needs a look; newest first within a category.
  look: IssueGroup[];
  carriedOn: IssueGroup[];
  total: number;
};

// Events that aren't problems: refused tool calls, and a cancel you asked for.
function isNoise(e: EventOut): boolean {
  const d = e.data as Data;
  if (e.kind === "tool.call") return typeof d.error === "string" && d.error.startsWith(REFUSED);
  return e.kind === "job.cancel_requested";
}

const str = (d: Data, k: string) => (typeof d[k] === "string" ? (d[k] as string) : null);

// `events` newest first. `turns` says how each event's turn ended, where known.
export function groupIssues(events: EventOut[], turns: Turn[]): Issues {
  const ended = new Map(turns.map((t) => [t.job_id, t.status]));
  const groups = new Map<string, IssueGroup & { category: string }>();
  for (const e of events) {
    if (isNoise(e)) continue;
    const category = CATEGORIES.find((c) => c.matches(e)) ?? { key: "other", label: "other warnings" };
    const carriedOn = CARRIES_ON.has(e.kind) || (e.job_id !== null && ended.get(e.job_id) === "done");
    // Tool failures by tool, so the line can say "fetch_page ×3".
    const tool = e.kind === "tool.call" ? str(e.data as Data, "name") : null;
    const key = `${category.key}:${tool ?? ""}:${carriedOn ? "on" : "look"}`;
    const group = groups.get(key);
    if (group) group.count += 1;
    else groups.set(key, { key, category: category.key, label: tool ?? category.label, count: 1, newest: e, carriedOn });
  }
  const sorted = [...groups.values()].sort((a, b) => ORDER.indexOf(a.category) - ORDER.indexOf(b.category));
  return {
    look: sorted.filter((g) => !g.carriedOn),
    carriedOn: sorted.filter((g) => g.carriedOn),
    total: sorted.reduce((n, g) => n + g.count, 0),
  };
}

const things = (n: number) => (n === 1 ? "One thing" : `${n} things`);
const count = (groups: IssueGroup[]) => groups.reduce((n, g) => n + g.count, 0);

// The tile's headline, and the line under it.
export function headline(issues: Issues): { title: string; sub: string | null } {
  if (!issues.total) return { title: "Nothing went wrong.", sub: null };
  const look = count(issues.look);
  const on = count(issues.carriedOn);
  if (!look) return { title: `${things(on)} went wrong, and Virgil carried on.`, sub: "Nothing needs you." };
  return {
    title: look === 1 ? "One thing needs a look." : `${look} things need a look.`,
    sub: on ? `And ${things(on).toLowerCase()} went wrong that Virgil carried on from.` : null,
  };
}

// One event that needs a look, as a sentence, and a line under it saying
// what it cost.
export function describeIssue(e: EventOut): { text: string; where: string } {
  const d = e.data as Data;
  const s = (k: string) => str(d, k);
  const at = (where: string | null) => [e.kind, where].filter(Boolean).join(" · ");
  switch (e.kind) {
    case "job.orphaned":
      return { text: "A turn stopped: the backend restarted", where: at("the reply wasn't written") };
    case "job.error":
      return { text: `A turn failed${s("message") ? `: ${s("message")}` : ""}`, where: at(s("cause")) };
    case "job.status_save_failed":
      return { text: "A turn's end couldn't be saved", where: at("its conversation stays busy until a restart") };
    case "reply.empty":
      return { text: "A reply came back empty", where: at(s("finish_reason")) };
    case "reply.save_failed":
      return { text: "A reply couldn't be saved", where: at(s("error")) };
    case "tool.call":
      return {
        text: `${s("name") ?? "A tool"} failed: ${(s("error") ?? "no reason given").replace(/^WebError: /, "")}`,
        where: at(s("agent")),
      };
    case "http.error":
      return { text: `${s("method") ?? ""} ${s("path") ?? ""} answered ${d.status ?? "an error"}`.trim(), where: at(null) };
    case "chat.rejected":
      return { text: `A message was turned away: ${s("reason") ?? "no reason given"}`, where: at(`status ${d.status ?? "?"}`) };
    case "llm.call":
      return { text: `A model call failed${s("error") ? `: ${s("error")}` : ""}`, where: at(s("name")) };
    default:
      return { text: e.kind, where: summarize(d) };
  }
}

// A group Virgil carried on from, as one quiet line:
// "fetch_page ×3 · web_search_agent".
export function carriedOnLine(g: IssueGroup): string {
  const agent = g.newest.kind === "tool.call" ? str(g.newest.data as Data, "agent") : null;
  return [g.count > 1 ? `${g.label} ×${g.count}` : g.label, agent].filter(Boolean).join(" · ");
}

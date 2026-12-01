// A turn's "what it did", in a sentence: "Searched the web and read 2 pages ·
// 2 pages couldn't be read, it carried on". Home's rows and the Details panel
// both say it (docs/specs/Monitor.md §13.1).

import type { Turn } from "@/lib/api";

import { askedYou } from "./StageBar";

export type Did = {
  // The tool calls that ran (not ones skipped for the per-step limit).
  tools: { name: string; ok: boolean }[];
  agents: number;
  // The orchestrator's last decision was ask_user.
  asked: boolean;
  status: "running" | "done" | "error" | "cancelled";
};

const plural = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

// What a tool did when it worked, grouped: one phrase per kind of thing.
const PHRASES: { names: string[]; say: (n: number) => string }[] = [
  { names: ["web_search"], say: (n) => (n === 1 ? "searched the web" : `searched the web ${n} times`) },
  { names: ["fetch_page"], say: (n) => `read ${plural(n, "page", "pages")}` },
  { names: ["get_file"], say: (n) => `read ${plural(n, "file", "files")}` },
  { names: ["get_repo", "get_tree", "list_repos", "list_branches"], say: () => "looked through the repo" },
  { names: ["search_code"], say: () => "searched the code" },
  { names: ["list_commits", "get_commit", "compare"], say: () => "looked at commits" },
  { names: ["get_service_health"], say: () => "checked the services" },
];

// What failed, by kind.
function failedPhrase(name: string, n: number): string {
  if (name === "fetch_page") return n === 1 ? "1 page couldn't be read" : `${n} pages couldn't be read`;
  if (name === "get_file") return n === 1 ? "1 file couldn't be read" : `${n} files couldn't be read`;
  return `${name} failed${n > 1 ? ` ${n} times` : ""}`;
}

export function whatItDid({ tools, agents, asked, status }: Did): string {
  const done: string[] = [];
  const used = new Set<string>();
  for (const { names, say } of PHRASES) {
    const n = tools.filter((t) => t.ok && names.includes(t.name)).length;
    if (n) {
      done.push(say(n));
      names.forEach((x) => used.add(x));
    }
  }
  const other = tools.filter((t) => t.ok && !used.has(t.name)).length;
  if (other) done.push(`ran ${plural(other, "other tool", "other tools")}`);

  let text = done.length ? joinAnd(done) : agents ? "Looked into it" : asked ? "Asked you a question" : "Answered directly";
  if (done.length && asked) text += ", then asked you a question";
  text = text[0].toUpperCase() + text.slice(1);

  const failures = new Map<string, number>();
  for (const t of tools) if (!t.ok) failures.set(t.name, (failures.get(t.name) ?? 0) + 1);
  if (failures.size) {
    const said = [...failures].map(([name, n]) => failedPhrase(name, n)).join(", ");
    text += ` · ${said}${status === "done" ? ", it carried on" : ""}`;
  }
  return text;
}

// whatItDid for a turn from the list (GET /api/jobs).
export function turnDid(turn: Turn): string {
  const failed = turnFailures(turn);
  return whatItDid({
    tools: toolsRun(turn, failed),
    agents: turn.agents.filter((a) => a !== "ask_user").length,
    asked: turn.status !== "running" && askedYou(turn.stages),
    status: turn.status,
  });
}

// Calls that failed in a turn (tool or model), from its stages.
export function turnFailures(turn: Turn): number {
  return turn.stages.reduce((n, s) => n + s.fail_ms.length, 0);
}

// The turn's tool calls that ran. The list marks a call skipped for the
// per-step limit as not ok, like a failure; skipped ones take 0 ms, so a 0 ms
// "failure" is dropped, and the stages' count of real failures caps the rest.
function toolsRun(turn: Turn, failed: number): { name: string; ok: boolean }[] {
  let failures = 0;
  return turn.tools.flatMap<{ name: string; ok: boolean }>((t) => {
    if (t.ok) return [{ name: t.name ?? "a tool", ok: true }];
    if (t.latency_ms === 0 || failures >= failed) return [];
    failures += 1;
    return [{ name: t.name ?? "a tool", ok: false }];
  });
}

function joinAnd(parts: string[]): string {
  return parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

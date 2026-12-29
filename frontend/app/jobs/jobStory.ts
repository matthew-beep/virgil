// The job page's words: each stage and call of a turn as a short sentence,
// from the stages GET /api/jobs/{id}/timeline returns (docs/specs/Monitor.md §9.1).

import type { Stage, StageItem, Timeline } from "@/lib/api";

import { seconds } from "@/lib/format/serverFormat";

// A model call this long is marked slow. A guess at "worth a look", not a limit.
export const SLOW_MS = 15_000;

type Data = Record<string, unknown>;

const num = (v: unknown): number | null => (typeof v === "number" ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" ? v : null);
const count = (n: number) => n.toLocaleString();

export function isSlow(item: StageItem): boolean {
  return item.kind === "llm" && (item.ms ?? 0) >= SLOW_MS;
}

// What an agent's name looks like in a sentence: github_agent → GitHub agent.
export function agentLabel(name: string): string {
  const known: Record<string, string> = {
    github_agent: "GitHub agent",
    web_search_agent: "Web search agent",
    services_agent: "Services agent",
    vision_agent: "Vision agent",
    observability_agent: "Logs agent",
  };
  return known[name] ?? name.replace(/_/g, " ");
}

export function stageTitle(stage: Stage): string {
  switch (stage.kind) {
    case "decision":
      return "Decision";
    case "agent":
      return agentLabel(stage.name);
    case "reply":
      return "Reply";
    case "summary":
      return "Summarizing";
  }
}

// The stage's one line: what it chose, did, or wrote.
export function stageLine(stage: Stage): string {
  if (stage.status === "running") {
    if (stage.kind === "agent") return stage.items.length ? `Working · ${toolSummary(stage)}` : "Starting…";
    if (stage.kind === "reply") return "Writing the reply…";
    return "Working…";
  }
  switch (stage.kind) {
    case "decision": {
      if (stage.status === "error") return "Couldn't decide; the reply went ahead with what was found";
      const to =
        stage.next_action === "ask_user"
          ? "Chose to ask you"
          : stage.next_action
            ? `Chose the ${agentLabel(stage.next_action)}`
            : "Chose to answer";
      return stage.confidence !== null ? `${to} · confidence ${stage.confidence}` : to;
    }
    case "agent": {
      if (stage.status === "error") return `Stopped: a model call failed · ${toolSummary(stage)}`;
      if (stage.status === "cancelled") return `Stopped · ${toolSummary(stage)}`;
      const notes = [];
      if (stage.failed) notes.push(`${stage.failed} failed, carried on`);
      if (stage.skipped) notes.push(`${stage.skipped} over the per-step limit`);
      return [toolSummary(stage), ...notes].join(" · ");
    }
    case "reply":
      return replyLine(stage);
    case "summary":
      return stage.status === "error" ? "Summarizing failed" : "Summarized older messages to fit the context";
  }
}

// "get_file ×13, get_repo, get_tree", or "No tools" for an agent that only wrote.
function toolSummary(stage: Stage): string {
  const ran = stage.items.filter((i) => i.kind === "tool" && i.status !== "skipped");
  if (!ran.length) return "No tools";
  const byName = new Map<string, number>();
  for (const item of ran) byName.set(item.name, (byName.get(item.name) ?? 0) + 1);
  return [...byName].map(([name, n]) => (n > 1 ? `${name} ×${n}` : name)).join(", ");
}

function replyLine(stage: Stage): string {
  const call = stage.items.find((i) => i.kind === "llm");
  const end = stage.items.find((i) => i.kind === "event");
  const data = (end?.data ?? {}) as Data;
  const ttft = num((call?.data as Data | undefined)?.ttft_ms);
  if (stage.status === "cancelled") return `Stopped by you · ${count(num(data.length) ?? 0)} characters kept`;
  if (stage.status === "error") {
    if (end?.name === "reply.empty") return "The model returned no reply";
    if (end?.name === "reply.save_failed") return "The reply couldn't be saved";
    return `The model call failed${call?.error ? `: ${call.error}` : ""}`;
  }
  const parts = [];
  const length = num(data.length);
  if (length !== null) parts.push(`${count(length)} characters`);
  if (ttft !== null) parts.push(`first word in ${seconds(ttft)}`);
  if (data.truncated) parts.push("cut off: the context filled");
  return parts.join(" · ") || "Replied";
}

// One call's row: its name, a short detail, and how long it took.
export function itemName(item: StageItem, stage: Stage): string {
  if (item.kind === "llm") return stage.kind === "agent" ? "LLM call" : item.name === "chat_reply" ? "reply" : item.name;
  return item.name;
}

export function itemDetail(item: StageItem): string {
  const d = item.data as Data;
  if (item.status === "skipped") return "not run: over the per-step limit";
  if (item.status === "error" && item.error) return item.error;
  if (item.kind === "llm") {
    const bits = [];
    if (num(d.prompt_n) !== null) bits.push(`prompt ${count(num(d.prompt_n)!)}`);
    if (num(d.cache_n) !== null) bits.push(`cache ${count(num(d.cache_n)!)}`);
    if (num(d.gen_tokens) !== null) bits.push(`${count(num(d.gen_tokens)!)} tok`);
    const asked = Array.isArray(d.tool_calls) ? d.tool_calls.length : 0;
    if (asked) bits.push(`asked for ${asked} tool${asked === 1 ? "" : "s"}`);
    return bits.join(" · ");
  }
  if (item.name === "reply.saved") return [num(d.length) !== null && `${count(num(d.length)!)} chars`, str(d.model)].filter(Boolean).join(" · ");
  if (item.name === "reply.cut_short") return `${count(num(d.length) ?? 0)} chars kept · ${str(d.why) ?? ""}`;
  return "";
}

// The panel's sentence about a picked call.
export function itemSummary(item: StageItem, stage: Stage): string {
  const d = item.data as Data;
  const took = item.ms !== null ? seconds(item.ms) : null;
  if (item.status === "skipped")
    return "Not run. The agent asked for more tools in one step than it's allowed, and was told to ask again.";
  if (item.kind === "tool") {
    if (item.status === "error")
      return `The tool failed${took ? ` after ${took}` : ""}: ${item.error ?? "no reason given"}.${stage.status === "ok" ? " The agent carried on without it, so the turn wasn't affected." : ""}`;
    return `${agentLabel(stage.name)} ran ${item.name}${took ? ` in ${took}` : ""}.`;
  }
  if (item.kind === "llm") {
    if (item.status === "error") return `The model call failed: ${item.error ?? "no reason given"}.`;
    const who =
      item.name === "decision"
        ? "The orchestrator deciding what to do next"
        : item.name === "chat_reply"
          ? "The reply, streamed into the conversation"
          : `A step of the ${agentLabel(item.name)}`;
    let text = `${who}${took ? `, ${took}` : ""}.`;
    if (isSlow(item)) {
      text += ` Over the ${SLOW_MS / 1000} s mark.`;
      const prompt = num(d.prompt_n);
      if (num(d.cache_n) === 0 && prompt !== null && prompt > 2000)
        text += ` Nothing was cached, so all ${count(prompt)} prompt tokens were processed fresh.`;
    }
    return text;
  }
  if (item.name === "reply.saved") return "The reply was saved to the conversation.";
  if (item.name === "reply.cut_short") return "The reply was cut short; what had arrived was kept.";
  if (item.name === "reply.empty") return "The model finished without writing anything.";
  return item.name;
}

// The panel's fields: who, how long, and the call's own numbers.
export function itemFields(item: StageItem, stage: Stage): { k: string; v: string }[] {
  const d = item.data as Data;
  const fields = [
    { k: "stage", v: `${stage.n} · ${stage.name}` },
    { k: "status", v: item.status },
    { k: "took", v: item.ms !== null ? seconds(item.ms) : "–" },
    { k: "ended at", v: `+${(item.end_ms / 1000).toFixed(1)} s` },
  ];
  for (const key of ["prompt_n", "cache_n", "gen_tokens", "ttft_ms", "ctx_used", "ctx_max", "gen_per_sec", "length", "model"]) {
    if (d[key] !== undefined && d[key] !== null) fields.push({ k: key, v: String(d[key]) });
  }
  if (item.error) fields.push({ k: "error", v: item.error });
  return fields;
}

export type Stat = { k: string; v: string; sub: string; tone?: "attention" | "slow" | "live" };

// The strip across the top: how long, how much, the slowest call, the context, the model.
export function stats(timeline: Timeline, now: number): Stat[] {
  const items = timeline.stages.flatMap((s) => s.items.map((i) => ({ item: i, stage: s })));
  const llm = items.filter(({ item }) => item.kind === "llm");
  const tools = items.filter(({ item }) => item.kind === "tool" && item.status !== "skipped");
  const failed = items.filter(({ item }) => item.kind !== "event" && item.status === "error").length;
  const skipped = items.filter(({ item }) => item.status === "skipped").length;
  const running = timeline.status === "running";
  const total = (timeline.finished_at ? Date.parse(timeline.finished_at) : now) - Date.parse(timeline.created_at);
  const slowest = llm.reduce<(typeof llm)[number] | null>((a, b) => ((b.item.ms ?? 0) > (a?.item.ms ?? 0) ? b : a), null);
  const reply = llm.find(({ item }) => item.name === "chat_reply")?.item.data as Data | undefined;
  const used = num(reply?.ctx_used);
  const max = num(reply?.ctx_max);
  const saved = items.find(({ item }) => item.name === "reply.saved")?.item.data as Data | undefined;
  const model = str(saved?.model);
  const slow = llm.filter(({ item }) => isSlow(item)).length;
  return [
    { k: running ? "Elapsed" : "Duration", v: seconds(Math.max(0, total)), sub: running ? "still running" : timeline.status, tone: running ? "live" : undefined },
    { k: "LLM calls", v: String(llm.length), sub: slow ? `${slow} over ${SLOW_MS / 1000} s` : running ? "so far" : "none slow", tone: slow ? "slow" : undefined },
    {
      k: "Tool calls",
      v: String(tools.length),
      sub: failed ? `${failed} failed` : skipped ? `${skipped} skipped` : "none failed",
      tone: failed ? "attention" : undefined,
    },
    slowest
      ? {
          k: "Slowest call",
          v: seconds(slowest.item.ms ?? 0),
          sub: total > 0 ? `${Math.round(((slowest.item.ms ?? 0) / total) * 100)}% · ${slowest.stage.name}` : slowest.stage.name,
          tone: isSlow(slowest.item) ? "slow" : undefined,
        }
      : { k: "Slowest call", v: "–", sub: "none yet" },
    used !== null && max
      ? { k: "Context", v: `${Math.round((used / max) * 100)}%`, sub: `${count(used)} / ${count(max)}` }
      : { k: "Context", v: "–", sub: running ? "after the reply" : "not recorded" },
    model ? { k: "Model", v: model.split(/[-:]/)[0], sub: model.split(/[-:]/).slice(1).join("-") } : { k: "Model", v: "–", sub: running ? "after the reply" : "not recorded" },
  ];
}

// The turn's last word, under the stages: it asked you, it's still going, it failed.
export function ending(timeline: Timeline): { tone: "asked" | "live" | "attention" | "done"; text: string } | null {
  const decisions = timeline.stages.filter((s) => s.kind === "decision");
  const last = decisions[decisions.length - 1];
  if (timeline.status === "running") return { tone: "live", text: "Still running. New steps land here as they happen." };
  if (timeline.status === "error") return { tone: "attention", text: timeline.error ?? "The turn failed." };
  // Stopped: the last stage already says so.
  if (last?.next_action === "ask_user") return { tone: "asked", text: "Virgil needed more from you and asked in its reply." };
  return null;
}

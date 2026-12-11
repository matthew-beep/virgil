"use client";

import type { TimelineEntry } from "@/lib/api";

import { levelTone, seconds, summarize } from "@/lib/format/serverFormat";

// One timeline row, used by the job page's Raw timeline and Logs tabs.
export function Entry({ entry, offset }: { entry: TimelineEntry; offset: number }) {
  const tone = levelTone(entry.level);
  return (
    <li className={`tl-row ${entry.source} ${tone}`}>
      <details>
        <summary>
          <span className="tl-at">+{(offset / 1000).toFixed(2)}s</span>
          <span className={`tl-source ${entry.source}`}>{entry.source}</span>
          <span className="tl-kind">{entry.kind}</span>
          <span className="tl-text">{describe(entry)}</span>
          {entry.latency_ms !== null && <span className="tl-ms">{seconds(entry.latency_ms)}</span>}
        </summary>
        <pre className="ev-data">{JSON.stringify(entry.data, null, 2)}</pre>
      </details>
    </li>
  );
}

// One entry as a phrase: what was decided, called, or logged.
function describe({ source, kind, data }: TimelineEntry): string {
  const d = data as Record<string, any>;
  if (source === "line") return String(d.message ?? "").split("\n")[0];
  if (source === "event") return summarize(d);
  if (kind === "tool") {
    const args = Object.values(d.args ?? {}).filter((v) => typeof v === "string").join(", ");
    return `${d.agent ?? ""} · ${d.name}(${clip(args, 80)})${d.ok === false ? ` failed: ${d.error ?? ""}` : ""}`;
  }
  if (kind === "agent_decision") {
    if (Array.isArray(d.calls) && d.calls.length) return `${d.agent} calls ${d.calls.map((c: { name: string }) => c.name).join(", ")}`;
    return `${d.agent} reports back${d.outcome ? ` (${d.outcome})` : ""}${d.findings ? `: ${clip(d.findings, 100)}` : ""}`;
  }
  // The orchestrator's decision.
  if (d.next_action && d.next_action !== "ask_user") return `→ ${d.next_action}${d.query ? `: “${clip(d.query, 100)}”` : ""}`;
  return d.next_action === "ask_user" ? "→ ask the user" : "→ answer";
}

function clip(s: string, n: number): string {
  return s.length > n ? `${s.slice(0, n - 1)}…` : s;
}
